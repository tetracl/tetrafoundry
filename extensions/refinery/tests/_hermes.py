"""Load modules of the Hermes plugin directory, which is not an installed package."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

HERMES_DIR = Path(__file__).resolve().parents[1] / "hermes"


def load_hermes_module(name: str) -> ModuleType:
    """Import ``extensions/refinery/hermes/<name>.py`` from its path."""
    spec = importlib.util.spec_from_file_location(f"_refinery_{name}", HERMES_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
