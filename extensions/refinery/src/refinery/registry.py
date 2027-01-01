"""Registry and deployment reader for Refinery."""

from __future__ import annotations

import os
import re
from collections.abc import Hashable
from pathlib import Path
from typing import Any

import yaml

SCHEMA = "refinery.projects/1"

ALLOWED_PROJECT_KEYS = frozenset(
    {"name", "repo", "path", "key_metrics", "runs", "role", "site", "digest", "github_writes"}
)
ALLOWED_ROLES = frozenset({"maintainer", "follower"})
ALLOWED_SITES = frozenset({"auto", "private", "off"})
ALLOWED_GITHUB_WRITES = frozenset({"none", "lessons-prs"})

ALLOWED_DEPLOYMENT_KEYS = frozenset({"audience", "timezone", "machines", "publish", "schedule"})
ALLOWED_MACHINE_KEYS = frozenset({"jobs", "facts_dir", "facts_read", "site_dir"})
ALLOWED_JOBS = frozenset({"ingest", "digest", "atlas", "mine"})
ALLOWED_PUBLISH_KEYS = frozenset({"require"})

_NAME_RE = re.compile(r"[a-z0-9-]+")
_GITHUB_OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
_GITHUB_REPO_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")
_FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")


class RegistryError(ValueError):
    """Raised when the project registry or deployment configuration is invalid."""


class _YamlLoader(yaml.SafeLoader):
    """SafeLoader using YAML 1.2 booleans, string scalars, and duplicate-key rejection."""


_DROPPED_IMPLICIT_TAGS = frozenset(
    {
        "tag:yaml.org,2002:bool",
        "tag:yaml.org,2002:int",
        "tag:yaml.org,2002:float",
        "tag:yaml.org,2002:timestamp",
    }
)
_YamlLoader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in resolvers if tag not in _DROPPED_IMPLICIT_TAGS]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_YamlLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"\A(?:true|True|TRUE|false|False|FALSE)\Z"),
    list("tTfF"),
)


def _construct_unique_mapping(
    loader: _YamlLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    seen_explicit: set[Any] = set()
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, Hashable):
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found unhashable key",
                key_node.start_mark,
            )
        if key in seen_explicit:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        seen_explicit.add(key)
    return loader.construct_mapping(node, deep=deep)


_YamlLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def _is_closing_fence(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3:
        return False
    trimmed = stripped.rstrip(" \t")
    return len(trimmed) >= fence_len and set(trimmed) == {fence_char}


def _extract_yaml_block(text: str, *, source: str) -> str:
    """Extract the single fenced ``yaml`` code block from a Markdown document."""
    blocks: list[str] = []
    yaml_lines: list[str] = []
    fence_char: str | None = None
    fence_len = fence_indent = 0
    in_yaml = in_comment = False

    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence_char is not None:
            if _is_closing_fence(line, fence_char, fence_len):
                if in_yaml:
                    blocks.append("\n".join(yaml_lines))
                    yaml_lines.clear()
                    in_yaml = False
                fence_char = None
            elif in_yaml:
                cut = min(fence_indent, len(line) - len(line.lstrip(" ")))
                yaml_lines.append(line[cut:])
            continue

        if in_comment:
            in_comment = "-->" not in line
            continue

        stripped_left = line.lstrip(" \t")
        if stripped_left.startswith("<!--"):
            in_comment = "-->" not in stripped_left[4:]
            continue

        opened = _FENCE_OPEN_RE.match(line)
        if opened is not None:
            indent_str, fence, info = opened.groups()
            if fence[0] == "`" and "`" in info:
                continue
            fence_char, fence_len, fence_indent = fence[0], len(fence), len(indent_str)
            tokens = info.strip().split()
            in_yaml = bool(tokens) and tokens[0] == "yaml"
            yaml_lines = []

    if fence_char is not None and in_yaml:
        raise RegistryError(f"{source}: unclosed fenced yaml block")
    if len(blocks) != 1:
        raise RegistryError(f"{source}: expected 1 fenced yaml block, found {len(blocks)}")
    return blocks[0]


def _load_yaml_from_markdown(path: Path, *, label: str) -> Any:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise RegistryError(f"cannot read {label}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise RegistryError(f"cannot decode {label} as UTF-8: {exc}") from exc

    block = _extract_yaml_block(text, source=label)
    try:
        return yaml.load(block, Loader=_YamlLoader)
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        raise RegistryError(f"invalid YAML in {label}: {exc}") from exc


def _require_mapping(
    value: Any, *, context: str, allowed: frozenset[str] | None = None
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise RegistryError(f"{context}: expected a mapping")
    for key in value:
        if not isinstance(key, str):
            raise RegistryError(f"{context}: non-string key {key!r}")
    if allowed is not None:
        unknown = sorted(set(value) - allowed)
        if unknown:
            raise RegistryError(f"{context}: unknown key(s): {', '.join(unknown)}")
    return value


def _require_str(value: Any, *, context: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RegistryError(f"{context}: expected a non-empty string")
    return value


def _require_str_list(value: Any, *, context: str) -> list[str]:
    if not isinstance(value, list):
        raise RegistryError(f"{context}: expected a list of strings")
    return [_require_str(item, context=context) for item in value]


def _require_choice(value: Any, allowed: frozenset[str], *, context: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        opts = ", ".join(sorted(allowed))
        raise RegistryError(f"{context}: invalid value {value!r} (expected one of: {opts})")
    return value


def _require_name(value: Any, *, context: str) -> str:
    if not isinstance(value, str) or not _NAME_RE.fullmatch(value):
        raise RegistryError(f"{context}: invalid name {value!r} (expected [a-z0-9-]+)")
    return value


def _validate_repo(value: Any, *, entry_label: str) -> str:
    if not isinstance(value, str):
        raise RegistryError(f"project {entry_label!r}: missing or non-string 'repo'")
    parts = value.split("/")
    if len(parts) != 2 or not (
        _GITHUB_OWNER_RE.fullmatch(parts[0])
        and _GITHUB_REPO_RE.fullmatch(parts[1])
        and parts[1] not in {".", ".."}
    ):
        raise RegistryError(
            f"project {entry_label!r}: malformed repo {value!r} (expected owner/name)"
        )
    return value


def _expand_path(raw: str, *, context: str) -> str:
    expanded = Path(os.path.expanduser(raw))
    if not expanded.is_absolute():
        raise RegistryError(f"{context}: path {raw!r} did not resolve to an absolute path")
    return str(expanded)


def load_deployment(vault: Path) -> dict[str, Any]:
    """Load and validate ``<vault>/Refinery/Deployment.md``."""
    label = "Refinery/Deployment.md"
    raw = _load_yaml_from_markdown(Path(vault) / "Refinery" / "Deployment.md", label=label)
    data = _require_mapping(raw, context=label, allowed=ALLOWED_DEPLOYMENT_KEYS)

    if "audience" not in data:
        raise RegistryError(f"{label}: missing required key 'audience'")
    audience = _require_str(data["audience"], context=f"{label} 'audience'")

    timezone: str | None = None
    if "timezone" in data and data["timezone"] is not None:
        timezone = _require_str(data["timezone"], context=f"{label} 'timezone'")

    if "machines" not in data:
        raise RegistryError(f"{label}: missing required key 'machines'")
    raw_machines = _require_mapping(data["machines"], context=f"{label} 'machines'")
    if not raw_machines:
        raise RegistryError(f"{label}: 'machines' must declare at least one machine")

    machines: dict[str, dict[str, Any]] = {}
    for m_name, raw_cfg in raw_machines.items():
        _require_name(m_name, context=f"{label} 'machines'")
        m_ctx = f"{label} machine {m_name!r}"
        cfg = (
            {}
            if raw_cfg is None
            else _require_mapping(raw_cfg, context=m_ctx, allowed=ALLOWED_MACHINE_KEYS)
        )
        raw_jobs = cfg.get("jobs")
        jobs = [
            _require_choice(j, ALLOWED_JOBS, context=f"{m_ctx} 'jobs'")
            for j in (
                [] if raw_jobs is None else _require_str_list(raw_jobs, context=f"{m_ctx} 'jobs'")
            )
        ]
        norm: dict[str, Any] = {"jobs": jobs}
        for opt_str in ("facts_dir", "site_dir"):
            if opt_str in cfg and cfg[opt_str] is not None:
                norm[opt_str] = _require_str(cfg[opt_str], context=f"{m_ctx} '{opt_str}'")
        if "facts_read" in cfg and cfg["facts_read"] is not None:
            norm["facts_read"] = _require_str_list(
                cfg["facts_read"], context=f"{m_ctx} 'facts_read'"
            )
        machines[m_name] = norm

    publish: dict[str, Any] = {}
    if data.get("publish") is not None:
        raw_pub = _require_mapping(
            data["publish"], context=f"{label} 'publish'", allowed=ALLOWED_PUBLISH_KEYS
        )
        if raw_pub.get("require") is not None:
            publish["require"] = _require_str_list(
                raw_pub["require"], context=f"{label} 'publish.require'"
            )

    schedule: dict[str, str] = {}
    if data.get("schedule") is not None:
        for job, cron_expr in _require_mapping(
            data["schedule"], context=f"{label} 'schedule'"
        ).items():
            _require_choice(job, ALLOWED_JOBS, context=f"{label} 'schedule'")
            schedule[job] = _require_str(cron_expr, context=f"{label} 'schedule.{job}'")
    if schedule and timezone is None:
        raise RegistryError(f"{label}: 'timezone' is required when 'schedule' is set")

    return {
        "audience": audience,
        "timezone": timezone,
        "machines": machines,
        "publish": publish,
        "schedule": schedule,
    }


def _validate_project_entry(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise RegistryError(f"Refinery/Projects.md entry #{index}: expected a mapping")
    raw_name = raw.get("name")
    label = raw_name if isinstance(raw_name, str) and raw_name.strip() else f"entry #{index}"
    ctx = f"project {label!r}"
    entry_map = _require_mapping(raw, context=ctx, allowed=ALLOWED_PROJECT_KEYS)

    name = _require_name(raw_name, context=f"{ctx} 'name'")
    repo = _validate_repo(entry_map.get("repo"), entry_label=name)

    if "role" not in entry_map:
        raise RegistryError(f"project {name!r}: missing required key 'role'")
    role = _require_choice(entry_map["role"], ALLOWED_ROLES, context=f"project {name!r} 'role'")

    paths: dict[str, str] = {}
    if entry_map.get("path") is not None:
        for m_name, raw_path in _require_mapping(
            entry_map["path"], context=f"project {name!r} 'path'"
        ).items():
            _require_name(m_name, context=f"project {name!r} 'path'")
            paths[m_name] = _require_str(raw_path, context=f"project {name!r} 'path.{m_name}'")

    runs: dict[str, list[str]] = {}
    if entry_map.get("runs") is not None:
        for m_name, raw_dirs in _require_mapping(
            entry_map["runs"], context=f"project {name!r} 'runs'"
        ).items():
            _require_name(m_name, context=f"project {name!r} 'runs'")
            runs[m_name] = _require_str_list(raw_dirs, context=f"project {name!r} 'runs.{m_name}'")

    raw_metrics = entry_map.get("key_metrics")
    key_metrics = (
        []
        if raw_metrics is None
        else _require_str_list(raw_metrics, context=f"project {name!r} 'key_metrics'")
    )
    site = _require_choice(
        entry_map.get("site", "off"), ALLOWED_SITES, context=f"project {name!r} 'site'"
    )
    digest = entry_map.get("digest", True)
    if not isinstance(digest, bool):
        raise RegistryError(f"project {name!r}: 'digest' must be a boolean")
    github_writes = _require_choice(
        entry_map.get("github_writes", "none"),
        ALLOWED_GITHUB_WRITES,
        context=f"project {name!r} 'github_writes'",
    )

    return {
        "name": name,
        "repo": repo,
        "path": paths,
        "key_metrics": key_metrics,
        "runs": runs,
        "role": role,
        "site": site,
        "digest": digest,
        "github_writes": github_writes,
    }


def _load_project_entries(vault: Path) -> list[dict[str, Any]]:
    label = "Refinery/Projects.md"
    raw = _load_yaml_from_markdown(Path(vault) / "Refinery" / "Projects.md", label=label)
    if not isinstance(raw, list):
        raise RegistryError(f"{label}: expected a YAML list of projects")

    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        entry = _validate_project_entry(item, index)
        if entry["name"] in seen:
            raise RegistryError(f"duplicate project name {entry['name']!r}")
        seen.add(entry["name"])
        entries.append(entry)
    return entries


def load_deployment_for(vault: Path, machine: str | None = None) -> tuple[str, dict[str, Any]]:
    """Load the deployment and select ``machine``, or else the one in ``REFINERY_MACHINE``."""
    selected = os.environ.get("REFINERY_MACHINE") if machine is None else machine
    if selected is None or not selected.strip():
        raise RegistryError("no machine specified: pass --machine or set REFINERY_MACHINE")
    _require_name(selected, context="machine")
    deployment = load_deployment(Path(vault))
    if selected not in deployment["machines"]:
        raise RegistryError(f"machine {selected!r} is not declared in Refinery/Deployment.md")
    return selected, deployment


def load_projects(vault: Path, machine: str | None = None) -> dict[str, Any]:
    """Load projects from the vault and resolve paths for ``machine``."""
    vault_path = Path(vault)
    selected, deployment = load_deployment_for(vault_path, machine)
    declared_machines = deployment["machines"]

    resolved: list[dict[str, Any]] = []
    for entry in _load_project_entries(vault_path):
        name = entry["name"]
        for field in ("path", "runs"):
            for m_name in entry[field]:
                if m_name not in declared_machines:
                    raise RegistryError(
                        f"project {name!r}: undeclared machine {m_name!r} in '{field}'"
                    )
        resolved_path = (
            _expand_path(entry["path"][selected], context=f"project {name!r} 'path.{selected}'")
            if selected in entry["path"]
            else None
        )
        resolved_runs = [
            _expand_path(p, context=f"project {name!r} 'runs.{selected}'")
            for p in entry["runs"].get(selected, [])
        ]
        resolved.append(
            {
                **entry,
                "path": resolved_path,
                "key_metrics": list(entry["key_metrics"]),
                "runs": resolved_runs,
            }
        )
    return {"schema": SCHEMA, "machine": selected, "projects": resolved}


def list_projects(vault: Path) -> list[dict[str, Any]]:
    """Load every project entry in ``Projects.md`` without requiring a machine."""
    return _load_project_entries(Path(vault))


def find_project(vault: Path, name: str) -> dict[str, Any]:
    """Look up a single project entry in ``Projects.md`` without requiring a machine."""
    for entry in _load_project_entries(Path(vault)):
        if entry["name"] == name:
            return entry
    raise RegistryError(f"unknown project {name!r} in Refinery/Projects.md")
