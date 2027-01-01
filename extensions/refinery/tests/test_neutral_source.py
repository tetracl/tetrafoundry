"""Acceptance test that the source names no deployment (M3 A4)."""

from __future__ import annotations

import re
from pathlib import Path
from zoneinfo import available_timezones

import pytest

ROOT = Path(__file__).resolve().parents[1]
MACHINE_RE = re.compile(r"(?i)(?<![a-z])(?:laptop|server)(?![a-z])")
CRON_FIELD = r"(?:\*(?:/\d+)?|\d[\d,/-]*)"
CRON_RE = re.compile(rf"(?<![\w*/,.-])(?:{CRON_FIELD}[ \t]+){{4}}{CRON_FIELD}(?![\w*/,.-])")
ZONES = frozenset(zone for zone in available_timezones() if "/" in zone)
ZONE_RE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+)+")


def _findings(text: str) -> list[str]:
    zones = [match for match in ZONE_RE.findall(text) if match in ZONES]
    return [*MACHINE_RE.findall(text), *CRON_RE.findall(text), *zones]


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_source_names_no_deployment() -> None:
    """A4: no machine name, time zone or cron expression outside examples/ and tests/."""
    for bad in ("on the laptop", 'cron: "0 7 * * *"', "timezone: Europe/London"):
        assert _findings(bad), bad
    files = [
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and path.relative_to(ROOT).parts[0] not in {"examples", "tests"}
        and "__pycache__" not in path.parts
    ]
    assert {"src", "hermes", "skills"} <= {path.relative_to(ROOT).parts[0] for path in files}
    found = {
        str(path.relative_to(ROOT)): hits
        for path in files
        if (hits := _findings(path.read_text(encoding="utf-8")))
    }
    assert found == {}
