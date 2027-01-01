"""Load the Hermes plugin directory, which is not an installed package."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

HERMES_DIR = Path(__file__).resolve().parents[1] / "hermes"
_PACKAGE = "_refinery_hermes"


def load_hermes_module(name: str) -> ModuleType:
    """Import ``extensions/refinery/hermes/<name>.py`` as Hermes does: inside a package."""
    if _PACKAGE not in sys.modules:
        init = HERMES_DIR / "__init__.py"
        spec = importlib.util.spec_from_file_location(
            _PACKAGE, init, submodule_search_locations=[str(HERMES_DIR)]
        )
        assert spec is not None and spec.loader is not None
        package = importlib.util.module_from_spec(spec)
        sys.modules[_PACKAGE] = package
        spec.loader.exec_module(package)
    return importlib.import_module(f"{_PACKAGE}.{name}")
