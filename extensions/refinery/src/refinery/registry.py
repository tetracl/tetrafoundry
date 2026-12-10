"""Registry and deployment reader for Refinery."""

from __future__ import annotations

from pathlib import Path
from typing import Any

SCHEMA = "refinery.projects/1"


class RegistryError(ValueError):
    """Raised when the project registry or deployment configuration is invalid."""


def load_deployment(vault: Path) -> dict[str, Any]:
    """Load and validate ``<vault>/Refinery/Deployment.md``."""
    raise NotImplementedError("load_deployment is implemented in M2.T1")


def load_projects(vault: Path, machine: str | None = None) -> dict[str, Any]:
    """Load projects from the vault and resolve paths for ``machine``."""
    raise NotImplementedError("load_projects is implemented in M2.T1")


def find_project(vault: Path, name: str) -> dict[str, Any]:
    """Look up a single project entry in ``Projects.md`` without requiring a machine."""
    raise NotImplementedError("find_project is implemented in M2.T1")
