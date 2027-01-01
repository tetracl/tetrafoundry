"""Acceptance test that the source names no deployment (M3 A4)."""

from __future__ import annotations

import re
from pathlib import Path
from zoneinfo import available_timezones

import pytest

ROOT = Path(__file__).resolve().parents[1]
# The machine names of the example and the fixtures; other names cannot be recognised.
MACHINE_RE = re.compile(r"(?i)(?<![a-z])(?:laptop|server)(?![a-z])")
_NAMES = "jan feb mar apr may jun jul aug sep oct nov dec sun mon tue wed thu fri sat"


def _cron_field(value: str) -> str:
    item = rf"(?:\*|{value}(?:-{value})?)(?:/\d{{1,2}})?"
    return rf"{item}(?:,{item})*"


_NUMERIC = _cron_field(r"\d{1,2}")
_NAMED = _cron_field(rf"(?:\d{{1,2}}|{'|'.join(_NAMES.split())})")
CRON_RE = re.compile(
    rf"(?i)(?<![\w*/,.-])(?:{_NUMERIC}[ \t]+){{3}}{_NAMED}[ \t]+{_NAMED}(?![\w*/,.-])"
)
ZONES = frozenset(available_timezones())
ZONE_RE = re.compile(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+)+")
# A zone without a slash, such as Japan, counts only as the value of a time zone setting.
ZONE_SETTING_RE = re.compile(r"(?i)time_?zone[\"']?[ \t]*[:=][ \t]*[\"']?([A-Za-z0-9+_-]+)")


def _findings(text: str) -> list[str]:
    names = [*ZONE_RE.findall(text), *ZONE_SETTING_RE.findall(text)]
    zones = [name for name in names if name in ZONES]
    return [*MACHINE_RE.findall(text), *CRON_RE.findall(text), *zones]


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_source_names_no_deployment() -> None:
    """A4: no machine name, time zone or cron expression outside examples/ and tests/."""
    for bad in (
        "on the laptop",
        'cron: "0 7 * * *"',
        "0,30 6-18/2 1 jan,JUL mon-fri",
        "timezone: Europe/London",
        'timezone = "Japan"',
    ):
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
