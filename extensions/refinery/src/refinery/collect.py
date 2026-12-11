"""GitHub task-record collector for kit repositories."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from refinery.registry import find_project
from refinery.summary import AGENT_SESSION_FOOTER, parse_summary

_T = TypeVar("_T")

SCHEMA = "refinery.records/1"
CACHE_SCHEMA = "refinery.github_cache/1"
_GH_LIST_LIMIT = 1000
_PROJECT_NAME_RE = re.compile(r"^[a-z0-9-]+$")
_ISSUE_URL_REPO_RE = re.compile(
    r"^https?://[^/]+/([^/]+/[^/]+)/issues/\d+(?:$|[?#])", re.IGNORECASE
)

_KIT_VERSION_RE = re.compile(
    r"<!--\s*tetrafoundry\s+kit\s+v(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\b[^>]*-->"
)
_MILESTONE_TITLE_RE = re.compile(r"^M(?P<num>\d+):\s*.+$")
_TASK_TITLE_RE = re.compile(r"^(?P<id>M(?P<m>\d+)\.T(?P<t>\d+)):")
_ADR_TITLE_RE = re.compile(r"^(?P<adr>ADR-\d+)\b")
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
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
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


def _parse_ts(raw: Any, *, field: str, exc_cls: type[Exception] = CollectorError) -> datetime:
    if not isinstance(raw, str) or not _ISO_UTC_RE.fullmatch(raw.strip()):
        raise exc_cls(f"invalid ISO-8601 UTC timestamp for {field}: {raw!r}")
    try:
        return datetime.fromisoformat(raw.strip().replace("Z", "+00:00")).astimezone(UTC)
    except ValueError as exc:
        raise exc_cls(f"invalid ISO-8601 UTC timestamp for {field}: {raw!r}") from exc


def _fmt_utc(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iter_plain_lines(text: str) -> list[str]:
    out: list[str] = []
    fence_char: str | None = None
    fence_len = 0
    in_comment = False
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence_char is not None:
            stripped = line.lstrip(" ")
            trimmed = stripped.rstrip(" \t")
            if (
                len(line) - len(stripped) <= 3
                and len(trimmed) >= fence_len
                and set(trimmed) == {fence_char}
            ):
                fence_char = None
            continue
        if in_comment:
            in_comment = "-->" not in line
            continue
        left = line.lstrip(" \t")
        if left.startswith("<!--"):
            in_comment = "-->" not in left[4:]
            continue
        opened = _FENCE_OPEN_RE.match(line)
        if opened is not None and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
            fence_char, fence_len = opened.group(1)[0], len(opened.group(1))
            continue
        out.append(_HTML_COMMENT_RE.sub("", line))
    return out


def _strip_token(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == "`" and text[-1] == "`":
        text = text[1:-1].strip()
    if len(text) >= 4 and text.startswith("**") and text.endswith("**"):
        text = text[2:-2].strip()
    return text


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
        if not is_bullet and not line.startswith("|") and line.count("|") < 2:
            continue
        cand = _LIST_PREFIX_RE.sub("", line, count=1).strip().removeprefix("|").removesuffix("|")
        parts = [p.strip() for p in cand.split("|")]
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


def _blocker_is_same_repo(node: dict[str, Any], repo: str | None) -> bool:
    if repo is None:
        return True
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
    return True


def _extract_blocked_by(
    raw_blocked: Any,
    *,
    repo: str | None = None,
    issue_states: dict[int, str] | None = None,
) -> list[int]:
    nodes = raw_blocked.get("nodes") if isinstance(raw_blocked, dict) else raw_blocked
    if not isinstance(nodes, list):
        return []
    out: set[int] = set()
    for n in nodes:
        if _is_int(n):
            if issue_states is None or issue_states.get(n) != "closed":
                out.add(n)
        elif isinstance(n, dict) and _is_int(n.get("number")):
            num = n["number"]
            use_live = (
                issue_states is not None and num in issue_states and _blocker_is_same_repo(n, repo)
            )
            state = issue_states[num] if use_live else str(n.get("state") or "OPEN").lower()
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
                "created": _fmt_utc(_parse_ts(c.get("createdAt"), field="comment.createdAt")),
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
    raw = os.environ.get("REFINERY_CACHE_DIR", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(os.path.expanduser(xdg)) if xdg else (Path.home() / ".cache")
    return base / "tetrafoundry-refinery"


def _resolve_cache_dir(cache_dir: Path | None) -> Path:
    if cache_dir is not None:
        return Path(os.path.expanduser(str(cache_dir)))
    return default_cache_dir()


def _cache_file_path(cache_dir: Path, project: str) -> Path:
    if not _PROJECT_NAME_RE.fullmatch(project):
        raise CollectorInputError(f"invalid project name: {project!r}")
    return cache_dir / "github" / f"{project}.json"


def _cache_ts_key(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def _field_list(fields: str) -> list[str]:
    return sorted({f.strip() for f in fields.split(",") if f.strip()})


def _empty_cache() -> dict[str, dict[str, dict[str, Any]]]:
    return {"issues": {}, "pulls": {}}


def _validate_cache_bucket(raw: Any) -> dict[str, dict[str, Any]] | None:
    if not isinstance(raw, dict):
        return None
    bucket: dict[str, dict[str, Any]] = {}
    for key, entry in raw.items():
        if (
            not isinstance(key, str)
            or not (key.isascii() and key.isdigit() and str(int(key)) == key)
            or not isinstance(entry, dict)
        ):
            return None
        updated_at, fields, data = entry.get("updated_at"), entry.get("fields"), entry.get("data")
        if (
            not isinstance(updated_at, str)
            or not updated_at
            or not isinstance(fields, list)
            or not all(isinstance(f, str) and f for f in fields)
            or not isinstance(data, dict)
        ):
            return None
        if "number" in data and (not _is_int(data["number"]) or data["number"] != int(key)):
            return None
        bucket[key] = {"updated_at": updated_at, "fields": sorted(set(fields)), "data": data}
    return bucket


def _load_cache(
    cache_path: Path, *, project: str, repo: str
) -> dict[str, dict[str, dict[str, Any]]]:
    try:
        if cache_path.is_symlink() or not cache_path.is_file():
            return _empty_cache()
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return _empty_cache()
    if (
        not isinstance(raw, dict)
        or raw.get("schema") != CACHE_SCHEMA
        or raw.get("project") != project
        or raw.get("repo") != repo
    ):
        return _empty_cache()
    issues, pulls = (
        _validate_cache_bucket(raw.get("issues")),
        _validate_cache_bucket(raw.get("pulls")),
    )
    return (
        {"issues": issues, "pulls": pulls}
        if issues is not None and pulls is not None
        else _empty_cache()
    )


def _save_cache(
    cache_path: Path, *, project: str, repo: str, cache: dict[str, dict[str, dict[str, Any]]]
) -> None:
    serialized = json.dumps(
        {
            "schema": CACHE_SCHEMA,
            "project": project,
            "repo": repo,
            "issues": cache["issues"],
            "pulls": cache["pulls"],
        },
        sort_keys=True,
        ensure_ascii=True,
    )
    tmp_path: Path | None = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{cache_path.name}.", suffix=".tmp", dir=cache_path.parent
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(serialized)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, cache_path)
            tmp_path = None
        finally:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
    except OSError:
        return


def _cached_detail_valid(kind: str, data: dict[str, Any], req_fields: list[str]) -> bool:
    for field in req_fields:
        if field not in data:
            return False
        val = data[field]
        if val is None:
            continue
        if field == "number" and not _is_int(val):
            return False
        if kind == "issue" and field == "blockedBy":
            if not (
                isinstance(val, list)
                or (isinstance(val, dict) and isinstance(val.get("nodes"), list))
            ):
                return False
        if kind == "pr" and field == "body" and not isinstance(val, str):
            return False
        if field in {"comments", "reviews", "statusCheckRollup"} and (
            not isinstance(val, list) or not all(isinstance(item, dict) for item in val)
        ):
            return False
    return True


def _load_or_fetch_detail(
    bucket: dict[str, dict[str, Any]],
    *,
    kind: str,
    number: int,
    repo: str,
    updated_key: str,
    fields: str,
    extract: Callable[[dict[str, Any]], _T],
) -> _T:
    req = _field_list(fields)
    entry = bucket.get(str(number))
    if (
        entry is not None
        and entry["updated_at"] == updated_key
        and set(req).issubset(entry["fields"])
        and _cached_detail_valid(kind, entry["data"], req)
    ):
        try:
            return extract(entry["data"])
        except (CollectorError, KeyError, TypeError, ValueError):
            pass
    data = _gh_view(kind, number, repo, fields)
    bucket[str(number)] = {"updated_at": updated_key, "fields": req, "data": data}
    return extract(data)


def _extract_pr_fields(
    best_pr: dict[str, Any], pr_detail: dict[str, Any], *, merged_at: str | None
) -> tuple[dict[str, Any], list[dict[str, Any]], int, list[str]]:
    pstate = _pr_state(best_pr)
    draft = bool(best_pr.get("isDraft", False))
    body = pr_detail.get("body") if isinstance(pr_detail.get("body"), str) else ""
    pr_record = {
        "number": best_pr["number"],
        "state": pstate,
        "draft": draft,
        "ready": pstate == "open" and not draft,
        "merged_at": merged_at,
        "checks": _normalize_checks(pr_detail.get("statusCheckRollup")),
        "summary": parse_summary(body),
    }
    reviews, unparsed = _merge_pr_reviews(pr_detail.get("reviews"))
    deviations = _parse_deviations(body)
    return pr_record, reviews, unparsed, deviations


def collect_github(
    vault: Path, project: str, *, since: str | None = None, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Collect normalised ``refinery.records/1`` data for ``project`` via ``gh``."""
    since_dt = (
        _parse_ts(since, field="--since", exc_cls=CollectorInputError)
        if since is not None
        else None
    )
    repo = find_project(Path(vault), project)["repo"]
    cache_path = _cache_file_path(_resolve_cache_dir(cache_dir), project)
    cache = _load_cache(cache_path, project=project, repo=repo)

    kit_version = _fetch_kit_version(repo)
    raw_issues = _gh_list("issue", repo, "number,title,state,labels,updatedAt")
    pr_fields = "number,title,state,isDraft,mergedAt,updatedAt,closingIssuesReferences"
    raw_pulls = _gh_list("pr", repo, pr_fields)

    issue_states: dict[int, str] = {}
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
            "updated_dt": _parse_ts(
                issue.get("updatedAt"), field=f"issue #{issue['number']}.updatedAt"
            ),
        }
        issue_states[norm["number"]] = norm["state"]
        current_issue_keys[str(norm["number"])] = _cache_ts_key(norm["updated_dt"])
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
    adr_prs: list[tuple[str, dict[str, Any]]] = []
    for pr in raw_pulls:
        if not isinstance(pr, dict) or not _is_int(pr.get("number")):
            raise CollectorError("malformed pull request entry from gh pr list")
        pr_rec = {
            **pr,
            "updated_dt": _parse_ts(pr.get("updatedAt"), field=f"pr #{pr['number']}.updatedAt"),
            "closing_nums": _closing_issues(pr, repo),
        }
        current_pr_keys[str(pr_rec["number"])] = _cache_ts_key(pr_rec["updated_dt"])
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
    unparsed_review_lines = 0
    for _m, _t, task_id, issue in sorted(task_issues, key=lambda x: (x[0], x[1], x[3]["number"])):
        best_pr = (
            max(prs_by_issue[issue["number"]], key=_pr_rank)
            if issue["number"] in prs_by_issue
            else None
        )
        eff_dt = max(issue["updated_dt"], best_pr["updated_dt"]) if best_pr else issue["updated_dt"]
        if since_dt is not None and eff_dt < since_dt:
            continue
        blocked_by, stop_notes = _load_or_fetch_detail(
            cache["issues"],
            kind="issue",
            number=issue["number"],
            repo=repo,
            updated_key=_cache_ts_key(issue["updated_dt"]),
            fields="number,blockedBy,comments",
            extract=lambda d: (
                _extract_blocked_by(d.get("blockedBy"), repo=repo, issue_states=issue_states),
                _extract_stop_notes(d.get("comments")),
            ),
        )
        pr_record: dict[str, Any] | None = None
        reviews: list[dict[str, Any]] = []
        deviations: list[str] = []
        if best_pr is not None:
            merged_raw = best_pr.get("mergedAt")
            merged_at = (
                _fmt_utc(_parse_ts(merged_raw, field=f"pr #{best_pr['number']}.mergedAt"))
                if merged_raw
                else None
            )
            pr_record, reviews, unparsed, deviations = _load_or_fetch_detail(
                cache["pulls"],
                kind="pr",
                number=best_pr["number"],
                repo=repo,
                updated_key=_cache_ts_key(best_pr["updated_dt"]),
                fields="number,body,statusCheckRollup,reviews",
                extract=lambda d, pr=best_pr, m_at=merged_at: _extract_pr_fields(
                    pr, d, merged_at=m_at
                ),
            )
            unparsed_review_lines += unparsed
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
                "updated": _fmt_utc(eff_dt),
            }
        )

    explorations: list[dict[str, Any]] = []
    for issue in sorted(exploration_issues, key=lambda i: i["number"]):
        if since_dt is not None and issue["updated_dt"] < since_dt:
            continue
        summary: dict[str, Any] | None = None
        if issue["state"] == "closed":
            summary = _load_or_fetch_detail(
                cache["issues"],
                kind="issue",
                number=issue["number"],
                repo=repo,
                updated_key=_cache_ts_key(issue["updated_dt"]),
                fields="number,comments",
                extract=lambda d, st=issue["state"]: _extract_exploration_summary(
                    st, d.get("comments")
                ),
            )
        explorations.append(
            {
                "issue": issue["number"],
                "title": issue["title"],
                "state": issue["state"],
                "summary": summary,
                "updated": _fmt_utc(issue["updated_dt"]),
            }
        )

    best_adr: dict[int, tuple[str, dict[str, Any]]] = {}
    for adr_id, pr in adr_prs:
        for num in pr["closing_nums"]:
            if num in decision_issues and (
                num not in best_adr or _pr_rank(pr) > _pr_rank(best_adr[num][1])
            ):
                best_adr[num] = (adr_id, pr)
    used_prs = {pr["number"] for _adr, pr in best_adr.values()}
    dec_entries: list[tuple[dict[str, Any], datetime]] = [
        (
            {
                "issue": num,
                "adr": adr_id,
                "title": str(pr.get("title") or "").strip(),
                "state": "open"
                if (decision_issues[num]["state"] == "open" or _pr_state(pr) == "open")
                else "closed",
            },
            max(decision_issues[num]["updated_dt"], pr["updated_dt"]),
        )
        for num, (adr_id, pr) in best_adr.items()
    ]
    dec_entries.extend(
        (
            {
                "issue": None,
                "adr": adr_id,
                "title": str(pr.get("title") or "").strip(),
                "state": "open" if _pr_state(pr) == "open" else "closed",
            },
            pr["updated_dt"],
        )
        for adr_id, pr in adr_prs
        if pr["number"] not in used_prs
    )
    dec_entries.extend(
        (
            {"issue": num, "adr": None, "title": issue["title"], "state": issue["state"]},
            issue["updated_dt"],
        )
        for num, issue in decision_issues.items()
        if num not in best_adr
    )
    decisions = sorted(
        [rec for rec, dt in dec_entries if since_dt is None or dt >= since_dt],
        key=lambda d: (d["issue"] is None, d["issue"] or 0, d["adr"] or "", d["title"]),
    )

    pruned_cache = {
        "issues": {
            k: v for k, v in cache["issues"].items() if current_issue_keys.get(k) == v["updated_at"]
        },
        "pulls": {
            k: v for k, v in cache["pulls"].items() if current_pr_keys.get(k) == v["updated_at"]
        },
    }
    _save_cache(cache_path, project=project, repo=repo, cache=pruned_cache)

    return {
        "schema": SCHEMA,
        "project": project,
        "collected": _fmt_utc(datetime.now(UTC)),
        "kit_version": kit_version,
        "unparsed_review_lines": unparsed_review_lines,
        "milestones": milestones,
        "tasks": tasks,
        "explorations": explorations,
        "decisions": decisions,
    }
