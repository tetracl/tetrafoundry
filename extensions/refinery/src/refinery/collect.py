"""GitHub task-record collector for kit repositories."""

from __future__ import annotations

import base64
import errno
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from refinery import __version__
from refinery.registry import find_project
from refinery.summary import (
    AGENT_SESSION_FOOTER,
    is_valid_summary,
    iter_markdown_lines,
    parse_summary,
)

SCHEMA = "refinery.records/1"
CACHE_SCHEMA = "refinery.github_cache/3"
_GH_LIST_LIMIT = 1000
_ISSUE_URL_REPO_RE = re.compile(
    r"^https?://[^/]+/([^/]+/[^/]+)/issues/\d+(?:$|[?#])", re.IGNORECASE
)
_UTC_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_FINDING_STATUSES = frozenset({"confirmed", "withdrawn", "fixed"})

_KIT_VERSION_RE = re.compile(
    r"<!--\s*tetrafoundry\s+kit\s+v(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\b[^>]*-->"
)
_MILESTONE_TITLE_RE = re.compile(r"^M(?P<num>\d+):\s*.+$")
_TASK_TITLE_RE = re.compile(r"^(?P<id>M(?P<m>\d+)\.T(?P<t>\d+)):")
# A proposal can have no number yet; then only the prefix ``ADR-`` is there.
_ADR_TITLE_RE = re.compile(r"^(?:(?P<adr>ADR-\d+)\b|ADR-)")
_ROUND_HEADER_RE = re.compile(
    r"^ {0,3}(?:"
    r"#{1,6}[ \t]+.*\bround[ \t]+(?P<r1>\d+)\b"
    r"|\*{2}[^*]*\bround[ \t]+(?P<r2>\d+)\b[^*]*\*{2}[ \t]*:?[ \t]*$"
    r"|(?:review[ \t]+)?round[ \t]+(?P<r3>\d+)[ \t]*(?:[:\u2014\u2013-].*)?$"
    r")",
    re.IGNORECASE,
)
_DEVIATIONS_HEADING_RE = re.compile(
    r"^ {0,3}#{1,6}[ \t]+deviations(?:\s+from\s+(?:the\s+)?plan)?[ \t]*$", re.IGNORECASE
)
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+.*|[ \t]*)$")
_LIST_PREFIX_RE = re.compile(r"^(?:[-*+]|\d+[.)])[ \t]+")
_META_BULLET_RE = re.compile(
    r"^[-*+][ \t]+(?:"
    r"\*\*[^*]+\*\*:?"
    r"|(?:reviewer\s+model|reviewers|commit(?:\s+reviewed)?|fix\s+commit"
    r"|base\s+branch|blocking\s+findings|full\s+diff[^:]*):[ \t]+"
    r")",
    re.IGNORECASE,
)
_TABLE_SEP_RE = re.compile(r"^\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$")
_FINDING_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*$")
_STRUCTURED_FINDING_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._-]*\d[A-Za-z0-9._-]*$")
_SEVERITY_PREFIX_RE = re.compile(r"^(?:blocking|should-fix|note)(?:$|[\s:(;.,-])")
_STATUS_RE = re.compile(r"^(?P<status>confirmed|withdrawn|fixed)(?:$|[\s:(;.,-])")
_COMMENT_ID_URL_RE = re.compile(r"#issuecomment-(\d+)$")
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

_SEVERITIES = frozenset({"blocking", "should-fix", "note"})
_PASS_CONCLUSIONS = frozenset({"SUCCESS", "NEUTRAL", "SKIPPED"})
_FAIL_CONCLUSIONS = frozenset(
    {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"}
)


class CollectorError(RuntimeError):
    """Raised when collecting GitHub records fails or ``gh`` is unavailable."""


class CollectorInputError(ValueError):
    """Raised when collector CLI arguments (such as ``--since``) are invalid."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def parse_utc(raw: Any, *, field: str, exc_cls: type[Exception] = CollectorError) -> datetime:
    if not isinstance(raw, str) or not _ISO_UTC_RE.fullmatch(raw.strip()):
        raise exc_cls(f"invalid ISO-8601 UTC timestamp for {field}: {raw!r}")
    try:
        return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OverflowError) as exc:
        raise exc_cls(f"invalid ISO-8601 UTC timestamp for {field}: {raw!r}") from exc


def format_utc(dt: datetime) -> str:
    """Return ``dt`` in UTC; fractions of a second are left out."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iter_plain_lines(text: str) -> list[str]:
    """Return lines outside container-aware fenced code blocks and HTML comments."""
    return [
        _HTML_COMMENT_RE.sub("", line)
        for line, in_fence, in_comment in iter_markdown_lines(text)
        if not in_fence and not in_comment
    ]


def _strip_token(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == "`" and text[-1] == "`":
        text = text[1:-1].strip()
    if len(text) >= 4 and text.startswith("**") and text.endswith("**"):
        text = text[2:-2].strip()
    return text


def _is_recognizable_short_finding(parts: list[str]) -> bool:
    """Return ``True`` if a non-bullet 1-pipe line is a recognizable malformed finding."""
    if len(parts) == 1:
        return _STRUCTURED_FINDING_ID_RE.fullmatch(_strip_token(parts[0])) is not None
    if len(parts) != 2:
        return False
    fid = _strip_token(parts[0])
    if not _FINDING_ID_RE.fullmatch(fid):
        return False
    second = re.sub(r"^[`*]+([a-z-]+)[`*]+", r"\1", _strip_token(parts[1]).lower())
    return (
        _SEVERITY_PREFIX_RE.match(second) is not None
        or _STATUS_RE.match(second) is not None
        or _STRUCTURED_FINDING_ID_RE.fullmatch(fid) is not None
    )


def _parse_review_lines(body: str) -> tuple[list[dict[str, str]], int, int]:
    """Return ``(findings, unparsed_lines, unparsed_pipe_lines)``."""
    findings: list[dict[str, str]] = []
    unparsed = unparsed_pipe = 0
    for raw_line in _iter_plain_lines(body):
        line = raw_line.strip()
        if not line or line == AGENT_SESSION_FOOTER or _ATX_HEADING_RE.match(raw_line):
            continue
        if _TABLE_SEP_RE.fullmatch(line):
            continue
        is_bullet = _LIST_PREFIX_RE.match(line) is not None
        if "|" not in line:
            if is_bullet and not _META_BULLET_RE.match(line):
                unparsed += 1
            continue
        cand = _LIST_PREFIX_RE.sub("", line, count=1).strip().removeprefix("|").removesuffix("|")
        parts = [p.strip() for p in cand.split("|")]
        if not is_bullet and not line.startswith("|") and line.count("|") < 2:
            if not _is_recognizable_short_finding(parts):
                continue
            unparsed += 1
            unparsed_pipe += 1
            continue
        if (
            len(parts) >= 2
            and parts[0].lower() in {"id", "finding", "finding id"}
            and parts[1].lower() == "severity"
        ):
            continue
        if len(parts) != 3 and len(parts) < 5:
            unparsed += 1
            unparsed_pipe += 1
            continue
        fid = _strip_token(parts[0])
        sev = _strip_token(parts[1]).lower()
        raw_status = re.sub(r"^[`*]+([a-z]+)[`*]+", r"\1", _strip_token(parts[-1]).lower())
        sm = _STATUS_RE.match(raw_status)
        if _FINDING_ID_RE.fullmatch(fid) and sev in _SEVERITIES and sm:
            findings.append({"id": fid, "severity": sev, "status": sm.group("status")})
        else:
            unparsed += 1
            unparsed_pipe += 1
    return findings, unparsed, unparsed_pipe


def parse_review_comment(body: str) -> tuple[list[dict[str, str]], int]:
    """Parse structured review findings; returns ``(findings, unparsed_lines)``."""
    findings, unparsed, _ = _parse_review_lines(body)
    return findings, unparsed


def _parse_deviations(body: str) -> list[str]:
    in_section = False
    section_lines: list[str] = []
    for raw_line in _iter_plain_lines(body):
        stripped = raw_line.strip()
        if not in_section:
            in_section = _DEVIATIONS_HEADING_RE.match(raw_line) is not None
            continue
        if _ATX_HEADING_RE.match(raw_line) or stripped == AGENT_SESSION_FOOTER:
            break
        section_lines.append(raw_line)

    entries: list[tuple[bool, str]] = []
    for idx, raw_line in enumerate(section_lines):
        stripped = raw_line.strip()
        if not stripped or _TABLE_SEP_RE.fullmatch(stripped):
            continue
        next_nonblank = next((s.strip() for s in section_lines[idx + 1 :] if s.strip()), "")
        if _TABLE_SEP_RE.fullmatch(next_nonblank):
            continue
        bullet = _LIST_PREFIX_RE.match(stripped)
        if bullet is not None:
            entries.append((True, stripped[bullet.end() :].strip()))
        elif entries and entries[-1][0] and raw_line[:1] in {" ", "\t"}:
            entries[-1] = (True, f"{entries[-1][1]} {stripped}")
        else:
            entries.append((False, stripped))

    has_bullets = any(is_b for is_b, _ in entries)
    return [
        text
        for is_b, text in entries
        if text
        and not re.fullmatch(r"none\.?", text, re.IGNORECASE)
        and not (has_bullets and not is_b and text.endswith(":"))
    ]


def _extract_round(body: str) -> int | None:
    for line in _iter_plain_lines(body):
        m = _ROUND_HEADER_RE.match(line)
        if m is not None:
            return int(m.group("r1") or m.group("r2") or m.group("r3"))
    return None


def _merge_pr_reviews(raw_reviews: Any) -> tuple[list[dict[str, Any]], int]:
    if not isinstance(raw_reviews, list):
        return [], 0
    ordered = sorted(
        enumerate(raw_reviews),
        key=lambda p: (str(p[1].get("submittedAt") or "") if isinstance(p[1], dict) else "", p[0]),
    )
    rounds: dict[int, list[dict[str, str]]] = {}
    round_pos: dict[int, dict[str, int]] = {}
    latest_round_by_id: dict[str, int] = {}
    unparsed_total = 0

    def _upsert(rnum: int, item: dict[str, str]) -> None:
        bucket = rounds.setdefault(rnum, [])
        pos_map = round_pos.setdefault(rnum, {})
        fid = item["id"]
        if fid in pos_map:
            bucket[pos_map[fid]] = item
        else:
            pos_map[fid] = len(bucket)
            bucket.append(item)
        latest_round_by_id[fid] = rnum

    for _, review in ordered:
        body = review.get("body") if isinstance(review, dict) else None
        if not isinstance(body, str) or not body.strip():
            continue
        round_num = _extract_round(body)
        findings, unparsed, unparsed_pipe = _parse_review_lines(body)
        if round_num is not None:
            unparsed_total += unparsed
            rounds.setdefault(round_num, [])
            round_pos.setdefault(round_num, {})
            for item in findings:
                _upsert(round_num, item)
            continue
        if not findings:
            unparsed_total += unparsed_pipe
            continue
        unparsed_total += unparsed
        new_round: int | None = None
        for item in findings:
            target = latest_round_by_id.get(item["id"])
            if target is None:
                if new_round is None:
                    new_round = (max(rounds) + 1) if rounds else 1
                target = new_round
            _upsert(target, item)
    return [{"round": r, "findings": rounds[r]} for r in sorted(rounds)], unparsed_total


def _normalize_checks(rollup: Any) -> str:
    if not isinstance(rollup, list) or not rollup:
        return "none"
    has_pending = has_pass = False
    for item in rollup:
        if not isinstance(item, dict):
            continue
        if "status" in item or "conclusion" in item:
            status, concl = (
                str(item.get("status") or "").upper(),
                str(item.get("conclusion") or "").upper(),
            )
            if status != "COMPLETED" or not concl:
                has_pending = True
            elif concl in _FAIL_CONCLUSIONS:
                return "fail"
            elif concl in _PASS_CONCLUSIONS:
                has_pass = True
            else:
                has_pending = True
        elif "state" in item:
            state = str(item.get("state") or "").upper()
            if state in {"FAILURE", "ERROR"}:
                return "fail"
            has_pass = has_pass or state == "SUCCESS"
            has_pending = has_pending or state != "SUCCESS"
    return "pending" if has_pending else ("pass" if has_pass else "none")


def _blocker_is_same_repo(node: dict[str, Any], repo: str) -> bool:
    url = node.get("url")
    if isinstance(url, str) and url:
        m = _ISSUE_URL_REPO_RE.match(url.strip())
        if m is not None:
            return m.group(1).lower() == repo.lower()
    rrepo = node.get("repository")
    if isinstance(rrepo, dict):
        owner = rrepo.get("owner")
        login = owner.get("login") if isinstance(owner, dict) else owner
        if isinstance(login, str) and isinstance(rrepo.get("name"), str):
            return f"{login}/{rrepo['name']}".lower() == repo.lower()
    return False


def _extract_blocker_entries(raw_blocked: Any, *, repo: str) -> list[dict[str, Any]]:
    nodes = raw_blocked.get("nodes") if isinstance(raw_blocked, dict) else raw_blocked
    if not isinstance(nodes, list):
        return []
    entries: list[dict[str, Any]] = []
    for n in nodes:
        if _is_int(n):
            entries.append({"number": n, "state": "open", "same_repo": False})
        elif isinstance(n, dict) and _is_int(n.get("number")):
            state = "closed" if str(n.get("state") or "OPEN").lower() == "closed" else "open"
            entries.append(
                {
                    "number": n["number"],
                    "state": state,
                    "same_repo": _blocker_is_same_repo(n, repo),
                }
            )
    return entries


def _blockers_complete(raw_blocked: Any) -> bool:
    """Return ``False`` when GitHub counts more blockers than it lists in a readable form."""
    if not isinstance(raw_blocked, dict):
        return True
    nodes = raw_blocked.get("nodes")
    readable = [n for n in nodes or [] if isinstance(n, dict) and _is_int(n.get("number"))]
    total = raw_blocked.get("totalCount")
    return len(readable) >= max(len(nodes or []), total if _is_int(total) else 0)


def _resolve_blocked_by(
    entries: list[dict[str, Any]], *, issue_states: dict[int, str]
) -> list[int]:
    out: set[int] = set()
    for b in entries:
        num = b["number"]
        state = issue_states[num] if (b["same_repo"] and num in issue_states) else b["state"]
        if state != "closed":
            out.add(num)
    return sorted(out)


def _has_agent_footer(body: Any) -> bool:
    if not isinstance(body, str):
        return False
    return any(line.strip() == AGENT_SESSION_FOOTER for line in _iter_plain_lines(body))


def _extract_stop_notes(raw_comments: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_comments, list):
        return []
    notes: list[dict[str, Any]] = []
    for c in raw_comments:
        if not isinstance(c, dict) or not _has_agent_footer(c.get("body")):
            continue
        cid = next((c[k] for k in ("databaseId", "id") if _is_int(c.get(k))), None)
        if (
            cid is None
            and isinstance(c.get("url"), str)
            and (m := _COMMENT_ID_URL_RE.search(c["url"]))
        ):
            cid = int(m.group(1))
        if cid is None:
            raise CollectorError("issue comment is missing an integer comment id")
        notes.append(
            {
                "comment": cid,
                "created": format_utc(parse_utc(c.get("createdAt"), field="comment.createdAt")),
            }
        )
    return sorted(notes, key=lambda n: (n["created"], n["comment"]))


def _extract_exploration_summary(state: str, raw_comments: Any) -> dict[str, Any] | None:
    if state != "closed" or not isinstance(raw_comments, list):
        return None
    bodies = [
        c["body"] for c in raw_comments if isinstance(c, dict) and isinstance(c.get("body"), str)
    ]
    if not bodies:
        return None
    for body in reversed(bodies):
        parsed = parse_summary(body)
        if any(v is not None for v in parsed["sections"].values()):
            return parsed
    return parse_summary(bodies[-1])


def _closing_issues(pr: dict[str, Any], repo: str) -> list[int]:
    refs, target, nums = pr.get("closingIssuesReferences"), repo.lower(), []
    if not isinstance(refs, list):
        return nums
    for ref in refs:
        if not isinstance(ref, dict) or not _is_int(ref.get("number")):
            continue
        rrepo = ref.get("repository")
        if isinstance(rrepo, dict):
            owner = rrepo.get("owner")
            login = owner.get("login") if isinstance(owner, dict) else owner
            if isinstance(login, str) and isinstance(rrepo.get("name"), str):
                if f"{login}/{rrepo['name']}".lower() != target:
                    continue
        nums.append(ref["number"])
    return nums


def _pr_state(pr: dict[str, Any]) -> str:
    raw = str(pr.get("state") or "").lower()
    return (
        "merged"
        if raw == "merged" or pr.get("mergedAt")
        else ("closed" if raw == "closed" else "open")
    )


def _merged_at(pr: dict[str, Any]) -> str | None:
    raw = pr.get("mergedAt")
    return format_utc(parse_utc(raw, field=f"pr #{pr['number']}.mergedAt")) if raw else None


def _checks_done(pr: dict[str, Any]) -> datetime | None:
    """Return when the last check finished; GitHub does not count this as an update."""
    rollup = pr.get("statusCheckRollup")
    field = f"pr #{pr['number']}.statusCheckRollup.completedAt"
    times = [
        parse_utc(item["completedAt"], field=field)
        for item in (rollup if isinstance(rollup, list) else [])
        if isinstance(item, dict) and item.get("completedAt")
    ]
    return max(times, default=None)


def _pr_status(pr: dict[str, Any]) -> dict[str, Any]:
    """Return the status fields that task pull requests and ``pulls`` entries share."""
    state, draft = _pr_state(pr), bool(pr.get("isDraft", False))
    return {
        "state": state,
        "draft": draft,
        "ready": state == "open" and not draft,
        "merged_at": _merged_at(pr),
        "checks": _normalize_checks(pr.get("statusCheckRollup")),
    }


def _pr_summary(pr: dict[str, Any]) -> dict[str, Any]:
    body = pr.get("body")
    return parse_summary(body if isinstance(body, str) else "")


def _pull_record(pr: dict[str, Any]) -> dict[str, Any]:
    author = pr.get("author")
    return {
        "number": pr["number"],
        "title": str(pr.get("title") or "").strip(),
        "bot": isinstance(author, dict) and author.get("is_bot") is True,
        **_pr_status(pr),
        "summary": _pr_summary(pr),
        "updated": format_utc(pr["updated_dt"]),
    }


def _decision_record(
    issue: dict[str, Any] | None, adr: tuple[str | None, dict[str, Any]] | None
) -> tuple[dict[str, Any], datetime]:
    """Merge a ``decision`` issue and its ADR pull request; also return the later update time."""
    adr_id, pr = adr if adr is not None else (None, None)
    issue_state = issue["state"] if issue is not None else None
    pr_state = _pr_state(pr) if pr is not None else None
    source = pr if pr is not None else issue
    assert source is not None
    record = {
        "issue": issue["number"] if issue is not None else None,
        "issue_state": issue_state,
        "adr": adr_id,
        "pr": {
            "number": pr["number"],
            "state": pr_state,
            "draft": bool(pr.get("isDraft", False)),
            "summary": _pr_summary(pr),
        }
        if pr is not None
        else None,
        "title": str(source.get("title") or "").strip(),
        "state": "open" if "open" in (issue_state, pr_state) else "closed",
    }
    return record, max(item["updated_dt"] for item in (issue, pr) if item is not None)


def _pr_rank(pr: dict[str, Any]) -> tuple[int, int]:
    return {"merged": 3, "open": 2, "closed": 1}.get(_pr_state(pr), 0), int(pr["number"])


def _run_gh(args: list[str], *, allow_not_found: bool = False) -> Any:
    gh_bin = shutil.which("gh")
    if gh_bin is None:
        raise CollectorError("gh is not installed or not on PATH")
    try:
        proc = subprocess.run(
            [gh_bin, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise CollectorError(f"failed to execute gh: {exc}") from exc
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        if allow_not_found and ("404" in err or "not found" in err.lower()):
            return None
        raise CollectorError(f"gh {' '.join(args[:2])} failed (exit {proc.returncode}): {err}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise CollectorError(f"gh {' '.join(args[:2])} returned invalid JSON: {exc}") from exc


def _gh_list(kind: str, repo: str, fields: str) -> list[Any]:
    cmd = [
        kind,
        "list",
        "--repo",
        repo,
        "--state",
        "all",
        "--limit",
        str(_GH_LIST_LIMIT),
        "--json",
        fields,
    ]
    res = _run_gh(cmd)
    if not isinstance(res, list):
        raise CollectorError(f"gh {kind} list must return a JSON array")
    if len(res) >= _GH_LIST_LIMIT:
        raise CollectorError(
            f"gh {kind} list returned {len(res)} items (reached --limit {_GH_LIST_LIMIT}); "
            "results may be truncated"
        )
    return res


def _gh_view(kind: str, number: int, repo: str, fields: str) -> dict[str, Any]:
    res = _run_gh([kind, "view", str(number), "--repo", repo, "--json", fields])
    if not isinstance(res, dict):
        raise CollectorError(f"malformed detail for {kind} #{number}")
    return res


def _fetch_kit_version(repo: str) -> str | None:
    payload = _run_gh(["api", f"repos/{repo}/contents/AGENTS.md"], allow_not_found=True)
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise CollectorError("unexpected AGENTS.md payload from gh api")
    content = payload.get("content")
    if not isinstance(content, str):
        return None
    if payload.get("encoding") == "base64":
        try:
            text = base64.b64decode(content).decode("utf-8-sig", errors="replace")
        except ValueError as exc:
            raise CollectorError(f"failed to decode AGENTS.md content: {exc}") from exc
    else:
        text = content.removeprefix("\ufeff")
    match = _KIT_VERSION_RE.search(text)
    return match.group("version") if match else None


def default_cache_dir() -> Path:
    """Return the default cache directory for Refinery."""
    if raw := os.environ.get("REFINERY_CACHE_DIR", "").strip():
        return Path(os.path.expanduser(raw))
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    xdg_path = Path(os.path.expanduser(xdg)) if xdg else None
    base = xdg_path if xdg_path and xdg_path.is_absolute() else Path.home() / ".cache"
    return base / "tetrafoundry-refinery"


def _is_within_dir(path: Path, root: Path) -> bool:
    try:
        root_res = root.resolve()
    except (OSError, RuntimeError):
        return False
    for cand in (path, path.parent):
        try:
            if cand.resolve().is_relative_to(root_res):
                return True
        except (OSError, RuntimeError):
            pass
    cur = Path(os.path.abspath(str(path)))
    for anc in (cur, *cur.parents):
        try:
            if anc.exists() and os.path.samefile(anc, root_res):
                return True
        except OSError:
            continue
    return False


def _valid_iso_utc(raw: Any) -> bool:
    if not isinstance(raw, str) or not _UTC_Z_RE.fullmatch(raw):
        return False
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _valid_issue_cache_entry(e: Any) -> bool:
    if not (
        isinstance(e, dict)
        and isinstance(e.get("updated_at"), str)
        and e["updated_at"]
        and set(e) <= {"updated_at", "task", "exploration_summary"}
        and ("task" in e or "exploration_summary" in e)
    ):
        return False
    if "task" in e:
        t = e["task"]
        if not (isinstance(t, dict) and set(t) == {"stop_notes"}):
            return False
        ns = t["stop_notes"]
        ok_n = isinstance(ns, list) and all(
            isinstance(n, dict)
            and set(n) == {"comment", "created"}
            and _is_int(n["comment"])
            and _valid_iso_utc(n["created"])
            for n in ns
        )
        if not ok_n:
            return False
    exp = e.get("exploration_summary")
    return exp is None or is_valid_summary(exp)


def _valid_pr_cache_entry(e: Any) -> bool:
    keys = {"updated_at", "summary", "reviews", "unparsed_review_lines", "deviations"}
    return (
        isinstance(e, dict)
        and set(e) == keys
        and isinstance(e["updated_at"], str)
        and bool(e["updated_at"])
        and is_valid_summary(e["summary"])
        and _is_int(e["unparsed_review_lines"])
        and e["unparsed_review_lines"] >= 0
        and isinstance(e["deviations"], list)
        and all(isinstance(d, str) for d in e["deviations"])
        and isinstance(e["reviews"], list)
        and all(
            isinstance(r, dict)
            and set(r) == {"round", "findings"}
            and _is_int(r["round"])
            and isinstance(r["findings"], list)
            and all(
                isinstance(f, dict)
                and set(f) == {"id", "severity", "status"}
                and isinstance(f["id"], str)
                and isinstance(f["severity"], str)
                and f["severity"] in _SEVERITIES
                and isinstance(f["status"], str)
                and f["status"] in _FINDING_STATUSES
                for f in r["findings"]
            )
            for r in e["reviews"]
        )
    )


def _validate_cache_bucket(
    raw: Any, validator: Callable[[Any], bool]
) -> dict[str, dict[str, Any]] | None:
    if not isinstance(raw, dict):
        return None
    for k, v in raw.items():
        if not (isinstance(k, str) and k.isascii() and k.isdigit() and str(int(k)) == k):
            return None
        if not validator(v):
            return None
    return dict(raw)


def _open_cache_dir_fd(cache_root: Path, *, vault_root: Path, create: bool) -> int | None:
    """Open ``<cache_root>/github`` via ``O_NOFOLLOW`` outside ``vault_root``."""
    if _is_within_dir(cache_root, vault_root) or _is_within_dir(cache_root / "github", vault_root):
        raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")
    try:
        resolved_root = cache_root.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise OSError(errno.ELOOP, "cache directory could not be resolved safely") from exc
    if resolved_root.is_symlink() or _is_within_dir(resolved_root, vault_root):
        raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")

    vault_id: tuple[int, int] | None = None
    try:
        vst = os.stat(vault_root.resolve(strict=True))
        vault_id = (vst.st_dev, vst.st_ino)
    except (OSError, RuntimeError):
        vault_id = None

    anchor_dir = resolved_root
    pending: list[str] = ["github"]
    while not anchor_dir.exists() and anchor_dir != anchor_dir.parent:
        pending.insert(0, anchor_dir.name)
        anchor_dir = anchor_dir.parent
    if not create and len(pending) > 1:
        return None
    if _is_within_dir(anchor_dir, vault_root):
        raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")

    dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        cur_fd = os.open(anchor_dir, dir_flags)
    except FileNotFoundError:
        if not create:
            return None
        raise
    try:
        canon_anchor = anchor_dir.resolve(strict=True)
        if _is_within_dir(canon_anchor, vault_root):
            raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")
        verify_anchor = os.open(canon_anchor, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if not os.path.sameopenfile(cur_fd, verify_anchor):
                raise OSError(errno.EACCES, "cache directory changed during validation")
        finally:
            os.close(verify_anchor)
        cur_st = os.fstat(cur_fd)
        if vault_id is not None and (cur_st.st_dev, cur_st.st_ino) == vault_id:
            raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")

        cur_path = anchor_dir
        for part in pending:
            try:
                next_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            except FileNotFoundError:
                if not create:
                    return None
                # Revalidate cur_fd identity & containment right before mkdir (A2-F12/F2-F10).
                canon_cur = cur_path.resolve(strict=True)
                if _is_within_dir(canon_cur, vault_root):
                    raise OSError(
                        errno.EACCES, "cache directory resolves inside REFINERY_VAULT"
                    ) from None
                verify_cur = os.open(canon_cur, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    if not os.path.sameopenfile(cur_fd, verify_cur):
                        raise OSError(
                            errno.EACCES, "cache directory moved before creation"
                        ) from None
                finally:
                    os.close(verify_cur)
                try:
                    os.mkdir(part, 0o755, dir_fd=cur_fd)
                except FileExistsError:
                    pass
                next_fd = os.open(part, dir_flags, dir_fd=cur_fd)
            try:
                nst = os.fstat(next_fd)
                if vault_id is not None and (nst.st_dev, nst.st_ino) == vault_id:
                    raise OSError(errno.EACCES, "cache directory resolves inside REFINERY_VAULT")
            except BaseException:
                os.close(next_fd)
                raise
            os.close(cur_fd)
            cur_fd = next_fd
            cur_path = cur_path / part

        canon_gh = (resolved_root / "github").resolve(strict=True)
        if _is_within_dir(canon_gh, vault_root):
            raise OSError(errno.EACCES, "cache subdirectory resolves inside REFINERY_VAULT")
        verify_gh = os.open(canon_gh, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if not os.path.sameopenfile(cur_fd, verify_gh):
                raise OSError(errno.EACCES, "cache subdirectory changed during validation")
        finally:
            os.close(verify_gh)
        result_fd = cur_fd
        cur_fd = -1
        return result_fd
    finally:
        if cur_fd >= 0:
            os.close(cur_fd)


def _verify_cache_dir_fd(cache_root: Path, gh_fd: int, *, vault_root: Path) -> None:
    """Re-verify ``gh_fd`` still matches ``<cache_root>/github`` outside ``vault_root``."""
    check_fd = _open_cache_dir_fd(cache_root, vault_root=vault_root, create=False)
    if check_fd is None:
        raise OSError(errno.EACCES, "cache directory vanished before commit")
    try:
        if not os.path.sameopenfile(gh_fd, check_fd):
            raise OSError(errno.EACCES, "cache directory changed before commit")
    finally:
        os.close(check_fd)


def _load_cache(
    cache_root: Path, filename: str, *, vault_root: Path, project: str, repo: str
) -> dict[str, dict[str, dict[str, Any]]]:
    empty: dict[str, dict[str, dict[str, Any]]] = {"issues": {}, "pulls": {}}
    gh_fd: int | None = None
    file_fd: int | None = None
    try:
        gh_fd = _open_cache_dir_fd(cache_root, vault_root=vault_root, create=False)
        if gh_fd is None:
            return empty
        file_fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=gh_fd)
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            return empty
        chunks: list[bytes] = []
        while chunk := os.read(file_fd, 65536):
            chunks.append(chunk)
        raw = json.loads(b"".join(chunks).decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError):
        return empty
    finally:
        if file_fd is not None:
            os.close(file_fd)
        if gh_fd is not None:
            os.close(gh_fd)
    if not (
        isinstance(raw, dict)
        and raw.get("schema") == CACHE_SCHEMA
        and raw.get("refinery_version") == __version__
        and raw.get("project") == project
        and raw.get("repo") == repo
    ):
        return empty
    issues = _validate_cache_bucket(raw.get("issues"), _valid_issue_cache_entry)
    pulls = _validate_cache_bucket(raw.get("pulls"), _valid_pr_cache_entry)
    return {"issues": issues, "pulls": pulls} if issues is not None and pulls is not None else empty


def _save_cache(
    cache_root: Path,
    filename: str,
    *,
    vault_root: Path,
    project: str,
    repo: str,
    cache: dict[str, dict[str, dict[str, Any]]],
) -> None:
    payload = json.dumps(
        {
            "schema": CACHE_SCHEMA,
            "refinery_version": __version__,
            "project": project,
            "repo": repo,
            **cache,
        },
        sort_keys=True,
        ensure_ascii=True,
    ).encode("utf-8")
    gh_fd: int | None = None
    tmp_name: str | None = None
    try:
        gh_fd = _open_cache_dir_fd(cache_root, vault_root=vault_root, create=True)
        assert gh_fd is not None
        open_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd: int | None = None
        for _ in range(32):
            cand = f".{filename}.{secrets.token_hex(8)}.tmp"
            try:
                fd = os.open(cand, open_flags, 0o600, dir_fd=gh_fd)
                tmp_name = cand
                break
            except FileExistsError:
                continue
        if fd is None or tmp_name is None:
            raise OSError(errno.EEXIST, "could not allocate cache temporary file")
        try:
            view = memoryview(payload)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        _verify_cache_dir_fd(cache_root, gh_fd, vault_root=vault_root)
        os.rename(tmp_name, filename, src_dir_fd=gh_fd, dst_dir_fd=gh_fd)
        tmp_name = None
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        sys.stderr.write(f"tf-refinery collect github: warning: could not write cache ({reason})\n")
    finally:
        if tmp_name is not None and gh_fd is not None:
            try:
                os.unlink(tmp_name, dir_fd=gh_fd)
            except OSError:
                pass
        if gh_fd is not None:
            os.close(gh_fd)


def collect_github(
    vault: Path, project: str, *, since: str | None = None, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Collect normalised ``refinery.records/1`` data for ``project`` via ``gh``."""
    return collect_project(vault, project, since=since, cache_dir=cache_dir).records


@dataclass(frozen=True)
class Collected:
    """Records of one project, with facts that ``refinery.records/1`` has no field for."""

    records: dict[str, Any]
    # When each item was last updated: ``{section: {handle: time}}``.
    updates: dict[str, dict[str, datetime]]
    # Tasks with an open blocker that is not an issue of this repository, or with more
    # blockers than GitHub listed.
    blocked_elsewhere: frozenset[int]
    # State, draft, ready, merge time and checks of every pull request, by number.
    pull_status: dict[int, dict[str, Any]]
    # The title of every issue and pull request, by handle.
    titles: dict[str, str]
    checks_done: dict[int, datetime | None]


def collect_project(
    vault: Path, project: str, *, since: str | None = None, cache_dir: Path | None = None
) -> Collected:
    """Collect one project's records and the facts a digest needs beside them."""
    since_dt = (
        parse_utc(since, field="--since", exc_cls=CollectorInputError)
        if since is not None
        else None
    )
    vault_path = Path(vault)
    repo = find_project(vault_path, project)["repo"]
    resolved_cache = (
        Path(os.path.expanduser(str(cache_dir))) if cache_dir is not None else default_cache_dir()
    )
    cache_filename = f"{project}.json"
    cache_path = resolved_cache / "github" / cache_filename
    if _is_within_dir(cache_path, vault_path) or _is_within_dir(resolved_cache, vault_path):
        raise CollectorInputError("cache directory must be outside REFINERY_VAULT")
    cache = _load_cache(
        resolved_cache, cache_filename, vault_root=vault_path, project=project, repo=repo
    )

    kit_version = _fetch_kit_version(repo)
    raw_issues = _gh_list("issue", repo, "number,title,state,labels,updatedAt,blockedBy")
    pr_fields = (
        "number,title,state,isDraft,mergedAt,updatedAt,closingIssuesReferences,"
        "statusCheckRollup,author,body"
    )
    raw_pulls = _gh_list("pr", repo, pr_fields)

    issue_states: dict[int, str] = {}
    titles: dict[str, str] = {}
    current_issue_keys: dict[str, str] = {}
    milestone_issues: list[tuple[int, dict[str, Any]]] = []
    task_issues: list[tuple[int, int, str, dict[str, Any]]] = []
    exploration_issues: list[dict[str, Any]] = []
    decision_issues: dict[int, dict[str, Any]] = {}
    for issue in raw_issues:
        if not isinstance(issue, dict) or not _is_int(issue.get("number")):
            raise CollectorError("malformed issue entry from gh issue list")
        raw_lbls = issue.get("labels") if isinstance(issue.get("labels"), list) else []
        labels = sorted(
            {
                lb if isinstance(lb, str) else lb["name"]
                for lb in raw_lbls
                if (isinstance(lb, str) and lb)
                or (isinstance(lb, dict) and isinstance(lb.get("name"), str) and lb["name"])
            }
        )
        title = str(issue.get("title") or "").strip()
        norm = {
            "number": issue["number"],
            "title": title,
            "state": "closed" if str(issue.get("state") or "").lower() == "closed" else "open",
            "labels": labels,
            # From the list call: a blocker elsewhere can close without a change of this issue.
            "blockers": _extract_blocker_entries(issue.get("blockedBy"), repo=repo),
            "blockers_complete": _blockers_complete(issue.get("blockedBy")),
            "updated_dt": parse_utc(
                issue.get("updatedAt"), field=f"issue #{issue['number']}.updatedAt"
            ),
        }
        issue_states[norm["number"]] = norm["state"]
        titles[f"issue:{norm['number']}"] = title
        current_issue_keys[str(norm["number"])] = norm["updated_dt"].astimezone(UTC).isoformat()
        if "milestone" in labels and (m := _MILESTONE_TITLE_RE.match(title)):
            milestone_issues.append((int(m.group("num")), norm))
        if "task" in labels and (tm := _TASK_TITLE_RE.match(title)):
            task_issues.append((int(tm.group("m")), int(tm.group("t")), tm.group("id"), norm))
        if "exploration" in labels:
            exploration_issues.append(norm)
        if "decision" in labels:
            decision_issues[norm["number"]] = norm

    current_pr_keys: dict[str, str] = {}
    prs_by_issue: dict[int, list[dict[str, Any]]] = {}
    adr_prs: list[tuple[str | None, dict[str, Any]]] = []
    all_prs: list[dict[str, Any]] = []
    for pr in raw_pulls:
        if not isinstance(pr, dict) or not _is_int(pr.get("number")):
            raise CollectorError("malformed pull request entry from gh pr list")
        pr_rec = {
            **pr,
            "updated_dt": parse_utc(pr.get("updatedAt"), field=f"pr #{pr['number']}.updatedAt"),
            "closing_nums": _closing_issues(pr, repo),
        }
        all_prs.append(pr_rec)
        titles[f"pr:{pr_rec['number']}"] = str(pr.get("title") or "").strip()
        current_pr_keys[str(pr_rec["number"])] = pr_rec["updated_dt"].astimezone(UTC).isoformat()
        for num in pr_rec["closing_nums"]:
            prs_by_issue.setdefault(num, []).append(pr_rec)
        if adr_m := _ADR_TITLE_RE.match(str(pr.get("title") or "").strip()):
            adr_prs.append((adr_m.group("adr"), pr_rec))

    m_counts: dict[int, list[int]] = {}
    for m_num, _t, _tid, issue in task_issues:
        pair = m_counts.setdefault(m_num, [0, 0])
        pair[0] += 1
        pair[1] += int(issue["state"] == "closed")
    milestones = [
        {
            "id": f"M{m_num}",
            "issue": issue["number"],
            "title": issue["title"],
            "state": issue["state"],
            "tasks_total": m_counts.get(m_num, [0, 0])[0],
            "tasks_closed": m_counts.get(m_num, [0, 0])[1],
        }
        for m_num, issue in sorted(milestone_issues, key=lambda x: (x[0], x[1]["number"]))
    ]

    tasks: list[dict[str, Any]] = []
    updates: dict[str, dict[str, datetime]] = {
        "milestones": {f"issue:{i['number']}": i["updated_dt"] for _m, i in milestone_issues},
        "tasks": {},
        "pulls": {},
        "explorations": {},
        "decisions": {},
    }
    blocked_elsewhere: set[int] = set()
    listed_prs = {pr["number"] for _adr, pr in adr_prs}
    unparsed_review_lines = 0
    for _m, _t, task_id, issue in sorted(task_issues, key=lambda x: (x[0], x[1], x[3]["number"])):
        best_pr = (
            max(prs_by_issue[issue["number"]], key=_pr_rank)
            if issue["number"] in prs_by_issue
            else None
        )
        if best_pr is not None:
            listed_prs.add(best_pr["number"])
        eff_dt = max(issue["updated_dt"], best_pr["updated_dt"]) if best_pr else issue["updated_dt"]
        if since_dt is not None and eff_dt < since_dt:
            continue
        ikey = str(issue["number"])
        iupd = current_issue_keys[ikey]
        ientry = cache["issues"].get(ikey)
        if ientry is not None and ientry["updated_at"] == iupd and "task" in ientry:
            task_cached = ientry["task"]
        else:
            detail = _gh_view("issue", issue["number"], repo, "number,comments")
            task_cached = {"stop_notes": _extract_stop_notes(detail.get("comments"))}
            updated_entry = dict(ientry) if (ientry and ientry["updated_at"] == iupd) else {}
            updated_entry.update({"updated_at": iupd, "task": task_cached})
            if issue["state"] == "closed" and "exploration" in issue["labels"]:
                updated_entry["exploration_summary"] = _extract_exploration_summary(
                    issue["state"], detail.get("comments")
                )
            cache["issues"][ikey] = updated_entry
        blocked_by = _resolve_blocked_by(issue["blockers"], issue_states=issue_states)
        if not issue["blockers_complete"] or any(
            not b["same_repo"] and b["state"] != "closed" for b in issue["blockers"]
        ):
            blocked_elsewhere.add(issue["number"])
        stop_notes = task_cached["stop_notes"]
        pr_record: dict[str, Any] | None = None
        reviews: list[dict[str, Any]] = []
        deviations: list[str] = []
        if best_pr is not None:
            pkey = str(best_pr["number"])
            pupd = current_pr_keys[pkey]
            pentry = cache["pulls"].get(pkey)
            if pentry is None or pentry["updated_at"] != pupd:
                pr_detail = _gh_view("pr", best_pr["number"], repo, "number,body,reviews")
                body = pr_detail.get("body") if isinstance(pr_detail.get("body"), str) else ""
                p_reviews, p_unparsed = _merge_pr_reviews(pr_detail.get("reviews"))
                pentry = {
                    "updated_at": pupd,
                    "summary": parse_summary(body),
                    "reviews": p_reviews,
                    "unparsed_review_lines": p_unparsed,
                    "deviations": _parse_deviations(body),
                }
                cache["pulls"][pkey] = pentry
            pr_record = {
                "number": best_pr["number"],
                **_pr_status(best_pr),
                "summary": pentry["summary"],
            }
            reviews, deviations = pentry["reviews"], pentry["deviations"]
            unparsed_review_lines += pentry["unparsed_review_lines"]
        updates["tasks"][f"issue:{issue['number']}"] = issue["updated_dt"]
        if best_pr is not None:
            updates["tasks"][f"pr:{best_pr['number']}"] = best_pr["updated_dt"]
        tasks.append(
            {
                "id": task_id,
                "issue": issue["number"],
                "title": issue["title"],
                "state": issue["state"],
                "labels": issue["labels"],
                "blocked_by": blocked_by,
                "stop_notes": stop_notes,
                "pr": pr_record,
                "reviews": reviews,
                "deviations": deviations,
                "updated": format_utc(eff_dt),
            }
        )

    explorations: list[dict[str, Any]] = []
    for issue in sorted(exploration_issues, key=lambda i: i["number"]):
        if since_dt is not None and issue["updated_dt"] < since_dt:
            continue
        summary: dict[str, Any] | None = None
        if issue["state"] == "closed":
            ekey = str(issue["number"])
            eupd = current_issue_keys[ekey]
            eentry = cache["issues"].get(ekey)
            if eentry and eentry["updated_at"] == eupd and "exploration_summary" in eentry:
                summary = eentry["exploration_summary"]
            else:
                detail = _gh_view("issue", issue["number"], repo, "number,comments")
                summary = _extract_exploration_summary(issue["state"], detail.get("comments"))
                updated_entry = dict(eentry) if (eentry and eentry["updated_at"] == eupd) else {}
                updated_entry.update({"updated_at": eupd, "exploration_summary": summary})
                cache["issues"][ekey] = updated_entry
        updates["explorations"][f"issue:{issue['number']}"] = issue["updated_dt"]
        explorations.append(
            {
                "issue": issue["number"],
                "title": issue["title"],
                "state": issue["state"],
                "summary": summary,
                "updated": format_utc(issue["updated_dt"]),
            }
        )

    best_adr: dict[int, tuple[str | None, dict[str, Any]]] = {}
    for adr_id, pr in adr_prs:
        for num in pr["closing_nums"]:
            if num in decision_issues and (
                num not in best_adr or _pr_rank(pr) > _pr_rank(best_adr[num][1])
            ):
                best_adr[num] = (adr_id, pr)
    used_prs = {pr["number"] for _adr, pr in best_adr.values()}
    dec_entries = [
        *(_decision_record(issue, best_adr.get(num)) for num, issue in decision_issues.items()),
        *(_decision_record(None, adr) for adr in adr_prs if adr[1]["number"] not in used_prs),
    ]
    pr_updates = {pr["number"]: pr["updated_dt"] for pr in all_prs}
    decisions: list[dict[str, Any]] = []
    for rec, dt in sorted(
        dec_entries,
        key=lambda e: (e[0]["issue"] is None, e[0]["issue"] or 0, e[0]["adr"] or "", e[0]["title"]),
    ):
        if since_dt is not None and dt < since_dt:
            continue
        decisions.append(rec)
        if rec["issue"] is not None:
            number = rec["issue"]
            updates["decisions"][f"issue:{number}"] = decision_issues[number]["updated_dt"]
        if rec["pr"] is not None:
            number = rec["pr"]["number"]
            updates["decisions"][f"pr:{number}"] = pr_updates[number]

    pulls: list[dict[str, Any]] = []
    for pr in sorted(all_prs, key=lambda p: p["number"]):
        if pr["number"] in listed_prs or (since_dt is not None and pr["updated_dt"] < since_dt):
            continue
        pulls.append(_pull_record(pr))
        updates["pulls"][f"pr:{pr['number']}"] = pr["updated_dt"]

    pruned_cache = {
        "issues": {
            k: v for k, v in cache["issues"].items() if current_issue_keys.get(k) == v["updated_at"]
        },
        "pulls": {
            k: v for k, v in cache["pulls"].items() if current_pr_keys.get(k) == v["updated_at"]
        },
    }
    _save_cache(
        resolved_cache,
        cache_filename,
        vault_root=vault_path,
        project=project,
        repo=repo,
        cache=pruned_cache,
    )

    records = {
        "schema": SCHEMA,
        "project": project,
        "collected": format_utc(datetime.now(UTC)),
        "kit_version": kit_version,
        "unparsed_review_lines": unparsed_review_lines,
        "milestones": milestones,
        "tasks": tasks,
        "explorations": explorations,
        "decisions": decisions,
        "pulls": pulls,
    }
    return Collected(
        records=records,
        updates=updates,
        blocked_elsewhere=frozenset(blocked_elsewhere),
        pull_status={pr["number"]: _pr_status(pr) for pr in all_prs},
        titles=titles,
        checks_done={pr["number"]: _checks_done(pr) for pr in all_prs},
    )
