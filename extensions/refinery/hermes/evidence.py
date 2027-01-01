"""Check and route texts from a model (design sections 10 and 12)."""

from __future__ import annotations

import json
import re
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .command import refinery

MAX_REDRAFTS = 2
UNVERIFIED = "⚠ unverified"
NOT_WRITTEN = "No explanation was written."

Row = tuple[str, str]  # where a line belongs, and the line
Ask = Callable[[list[str]], Any]

_HANDLE_END = r"(?![A-Za-z0-9])"


def plain(text: Any) -> str:
    """Make model text one line that cannot hide anything from the checker or load anything.

    Code spans, comments and links are not checked as prose, so their marks are removed.
    """
    line = " ".join(str(text).split()).replace("`", "").replace("%%", "%")
    line = line.replace("<", "&lt;").replace("[", "(").replace("]", ")")
    return line.replace(UNVERIFIED, "").lstrip("#>-*+=| ").strip()


def quoted(text: Any) -> str:
    """Show text from GitHub as it is, in a code span, where its numbers are not claims."""
    line = " ".join(str(text).split()).replace("`", "'").replace("<!--", "<!- -")
    # Obsidian plugins run code spans that start with these characters.
    return f"`{line.lstrip('=$ ') or '(no title)'}`"


def cite(text: str, *handles: str) -> str:
    """Add the evidence handles that a text does not name yet."""
    missing = [h for h in handles if not re.search(re.escape(h) + _HANDLE_END, text)]
    if not missing:
        return text
    return f"{text.rstrip().rstrip('.')} ({', '.join(missing)})."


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
            # The commands need a fact sheet; a digest has no measured numbers.
            paths = {"facts": Path(tmp, "facts.json"), "input": Path(tmp, name)}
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
        """Return ``refinery.routing/1`` for scored points; ``evidence`` is set by code."""
        candidates = [
            {
                "id": point["id"],
                "text": point["text"],
                "affects": point["affects"],
                "changes_decision": point["changes_decision"],
                "effect_key": None,
                "evidence": evidence[point["id"]],
            }
            for point in points
        ]
        return self.distill({"schema": "refinery.candidates/1", "candidates": candidates})


def settle(
    ask: Ask, render: Callable[[Any], tuple[list[Row], list[str]]], evidence: Evidence
) -> list[Row]:
    """Ask, check and redraft at most twice; mark what still does not resolve.

    ``render`` turns an answer into lines and names what the answer lacks.
    """
    problems: list[str] = []
    rows: list[Row] = []
    for _ in range(MAX_REDRAFTS + 1):
        rows, problems = render(ask(problems))
        claims = evidence.check("\n".join(line for _, line in rows))["claims"]
        open_claims = [claim for claim in claims if not claim["resolved"]]
        for claim in open_claims:
            line = rows[claim["line"] - 1][1].strip()
            problems.append(f"The {claim['kind']} {claim['text']!r} has no source, in: {line}")
        if not problems:
            break
    for number in {claim["line"] for claim in open_claims}:
        place, line = rows[number - 1]
        rows[number - 1] = (place, f"{line} {UNVERIFIED}")
    return rows


def read_points(
    answer: dict[str, Any], wanted: list[str], fixed: dict[str, str]
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return one valid point for each wanted ID, and what the model left out.

    ``fixed`` holds texts that code writes, whatever the model says.
    """
    raw = answer.get("points")
    given = {p.get("id"): p for p in raw if isinstance(p, dict)} if isinstance(raw, list) else {}
    points, problems = [], []
    for point_id in wanted:
        point = given.get(point_id, {})
        text = fixed.get(point_id) or plain(point.get("text") or "")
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
