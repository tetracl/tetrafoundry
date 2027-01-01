"""Check and route texts from a model (design sections 10 and 12)."""

from __future__ import annotations

import json
import platform
import re
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from .command import refinery

MAX_REDRAFTS = 2
UNVERIFIED = "⚠ unverified"
NOT_WRITTEN = "No explanation was written."

Row = tuple[str, str]  # where a line belongs, and the line
Ask = Callable[[list[str]], Any]
Draft = TypeVar("Draft")

# As the checker reads them, so that routing and checking see the same handles.
_URL_RE = re.compile(r"https?://[^\s<>()\[\]{}\"'|]+")
_HANDLE_RE = re.compile(
    r"(?<![A-Za-z0-9:/.-])(?<![A-Za-z0-9]_)"
    r"(?:(?:pr|issue|adr):\d{1,9}(?![A-Za-z0-9])"
    r"|(?:commit|file|fact|fig):[^\s()\[\]{}<>\"'`|]+|run:[A-Za-z0-9._:/-]+)"
)
# What must not reach a note (design section 3.8). Names of other hosts cannot be recognised.
_PRIVATE_RE = re.compile(
    r"-----BEGIN.*?(?:-----END[^-]*-----|$)"
    r"|\b(?:gh[oprsu]|github_pat)_\w{10,}|(?<![A-Za-z0-9])sk-[\w-]{17,}|AKIA[0-9A-Z]{16}"
    r"|(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]+"
    r"|[\w-]*(?:password|secret|token|api_?key)\s*=\s*(?:\"[^\"]*\"?|'[^']*'?|\S+)"
    r"|(?<![\w./~-])/(?:[\w.@+-]+/)+[\w.@+-]*|(?<!\w)~/\S+|\b[A-Za-z]:\\\S*",
    re.IGNORECASE,
)
_REMOVED = "(removed)"
_BOLD_RE = re.compile(r"(?<![\w*])\*\*(?=[^\s*])(.+?)(?<=[^\s*])\*\*(?![\w*])")


def _one_line(text: Any) -> str:
    """Return a string as one line without private data; anything else is no text."""
    if not isinstance(text, str):
        return ""
    line = _PRIVATE_RE.sub(_REMOVED, " ".join(text.split()))
    host = platform.node()
    for name in filter(None, (host, host.partition(".")[0])):  # the longer one first
        line = re.sub(rf"(?<![\w-]){re.escape(name)}(?![\w-])", _REMOVED, line, flags=re.IGNORECASE)
    return line


def plain(text: Any, *, note: bool = True) -> str:
    """Make model text one line that cannot hide anything from the checker or load anything.

    Code spans, fences, comments and links are not checked as prose, so their marks are removed.
    In a ``note``, signs that could start HTML become entities; a chat shows them as they are.
    """
    line = re.sub("~{2,}", "~", _one_line(text).replace("`", "")).replace("%%", "%")
    line = line.replace("[", "(").replace("]", ")").replace(UNVERIFIED, "")
    if note:
        line = line.replace("<", "&lt;").replace(">", "&gt;")
    else:
        line = _BOLD_RE.sub(r"\1", line)
        line = line.replace("<!--", "<!- -")  # last, so that no other step makes a comment
    # Marks of headings and lists go; a sign in front of a number stays.
    return re.sub(r"^(?:[#*|\s]|[-+](?=[-+\s]|$))+", "", line).strip()


def quoted(text: Any) -> str:
    """Show text from GitHub as it is, in a code span, where its numbers are not claims."""
    line = _one_line(text).replace("`", "'").replace("<!--", "<!- -")
    # Obsidian plugins run code spans that start with these characters.
    return f"`{line.lstrip('=$ ') or '(no title)'}`"


def cite(text: str, *handles: str) -> str:
    """Add the evidence handles that a text does not name yet; the last one always ends it."""
    named = handles_in(text)
    missing = [h for h in handles[:-1] if h not in named]
    if missing or handles and last_handle(text) != handles[-1]:
        missing.append(handles[-1])
    if not missing:
        return text
    return f"{text.rstrip().rstrip('.')} ({', '.join(missing)})."


def handles_in(*texts: str) -> set[str]:
    """Return the evidence handles that texts name; the checker does not look inside URLs."""
    found = (m for text in texts for m in _HANDLE_RE.finditer(_URL_RE.sub(" ", text)))
    return {m.group().rstrip(".,;:!?*_") for m in found}


def last_handle(line: str) -> str | None:
    """Return the handle that ends a line, which is where ``cite`` puts a line's own source."""
    end = line.replace(UNVERIFIED, "").rstrip(" .)")
    return next((handle for handle in handles_in(end) if end.endswith(handle)), None)


def confine(line: str, allowed: set[str]) -> tuple[str, list[str]]:
    """Mark a line that cites something its input does not name; also return the problem.

    The checker cannot see this, because the other source exists.
    """
    other = sorted(handles_in(line) - allowed)
    if not other:
        return line, []
    return f"{line} {UNVERIFIED}", [f"{', '.join(other)} is not a source of this line: {line}"]


class Evidence:
    """The records and repository that claims about one project are checked against."""

    def __init__(
        self, project: str, records: dict[str, Any] | None, *, repo: Path | None = None
    ) -> None:
        self._project = project
        self._records = records
        self._repo = repo

    def _run(self, command: str, name: str, text: str) -> dict[str, Any]:
        facts = {
            "schema": "refinery.facts/1",
            "id": "none",
            "project": self._project,
            "created": "1970-01-01T00:00:00Z",
            "source": "hermes",
            "facts": {},
            "noise": {},
            "figures": [],
        }
        with tempfile.TemporaryDirectory(prefix="refinery-") as tmp:
            # Files beside the input count as evidence, so it stands alone and its name is new.
            folder = Path(tmp, "input")
            folder.mkdir()
            # The commands need a fact sheet; a digest has no measured numbers.
            paths = {
                "facts": Path(tmp, "facts.json"),
                "input": folder / f"{uuid.uuid4().hex}-{name}",
            }
            paths["facts"].write_text(json.dumps(facts), "utf-8")
            paths["input"].write_text(text, "utf-8")
            args = [command, str(paths["input"]), "--facts", str(paths["facts"])]
            if self._records is not None:
                records = Path(tmp, "records.json")
                records.write_text(json.dumps(self._records), "utf-8")
                args += ["--records", str(records)]
            if self._repo is not None:
                args += ["--repo", str(self._repo)]
            return refinery(*args, ok=(0, 1) if command == "check-claims" else (0,))

    def check(self, text: str) -> dict[str, Any]:
        """Return ``refinery.claims/1`` for a draft."""
        return self._run("check-claims", "draft.md", text)

    def distill(self, candidates: dict[str, Any]) -> dict[str, Any]:
        """Return ``refinery.routing/1`` for a ``refinery.candidates/1`` document."""
        return self._run("distill", "candidates.json", json.dumps(candidates))

    def route(self, points: list[dict[str, Any]], evidence: dict[str, list[str]]) -> dict[str, Any]:
        """Return ``refinery.routing/1`` for scored points.

        ``evidence`` is set by code; whatever else a text cites has to resolve too.
        """
        candidates = [
            {
                "id": point["id"],
                "text": point["text"],
                "affects": point["affects"],
                "changes_decision": point["changes_decision"],
                "effect_key": None,
                "evidence": list(
                    dict.fromkeys([*evidence[point["id"]], *sorted(handles_in(point["text"]))])
                ),
            }
            for point in points
        ]
        return self.distill({"schema": "refinery.candidates/1", "candidates": candidates})


def _open_claims(lines: list[str], evidence: Evidence) -> list[dict[str, Any]]:
    claims = evidence.check("\n".join(lines))["claims"]
    return [claim for claim in claims if not claim["resolved"]]


def redraft(
    ask: Ask, read: Callable[[Any], tuple[Draft, list[str], list[str]]], evidence: Evidence
) -> Draft:
    """Ask and check, and ask again at most twice; return the last draft.

    ``read`` turns an answer into a draft, its lines, and what is wrong with it.
    """
    draft, lines, problems = read(ask([]))
    for attempt in range(MAX_REDRAFTS + 1):
        if attempt:
            draft, lines, problems = read(ask(problems))
        for claim in _open_claims(lines, evidence):
            line = lines[claim["line"] - 1].strip()
            problems.append(f"The {claim['kind']} {claim['text']!r} has no source, in: {line}")
        if not problems:
            break
    return draft


def mark(rows: list[Row], evidence: Evidence) -> list[Row]:
    """Mark every line with a claim that does not resolve."""
    marked = list(rows)
    for number in {claim["line"] for claim in _open_claims([line for _, line in rows], evidence)}:
        place, line = rows[number - 1]
        if not line.endswith(UNVERIFIED):
            marked[number - 1] = (place, f"{line} {UNVERIFIED}")
    return marked


def settle(
    ask: Ask, render: Callable[[Any], tuple[list[Row], list[str]]], evidence: Evidence
) -> list[Row]:
    """Draft lines that need no further step, and mark what still does not resolve."""

    def read(answer: Any) -> tuple[list[Row], list[str], list[str]]:
        rows, problems = render(answer)
        return rows, [line for _, line in rows], problems

    return mark(redraft(ask, read, evidence), evidence)


def read_points(
    answer: dict[str, Any], wanted: list[str], fixed: dict[str, str], *, note: bool = True
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return one valid point for each wanted ID, and what the model left out.

    ``fixed`` holds texts that code writes, whatever the model says.
    """
    raw = answer.get("points")
    given = {
        point["id"]: point
        for point in (raw if isinstance(raw, list) else [])
        if isinstance(point, dict) and isinstance(point.get("id"), str)
    }
    points, problems = [], []
    for point_id in wanted:
        point = given.get(point_id, {})
        text = fixed.get(point_id) or plain(point.get("text"), note=note)
        affects = point.get("affects")
        decision = point.get("changes_decision")
        if (
            not text
            or not isinstance(affects, list)
            or not all(isinstance(item, str) and item.strip() for item in affects)
            or decision not in ("yes", "no", "unclear")
        ):
            problems.append(f"The point {point_id} is missing or incomplete.")
            text, affects, decision = text or NOT_WRITTEN, [], "unclear"
        points.append(
            {"id": point_id, "text": text, "affects": affects, "changes_decision": decision}
        )
    return points, problems
