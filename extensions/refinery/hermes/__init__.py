"""Refinery for Hermes: tools, slash commands and the digest job (design section 18).

Needs the standard library, Hermes's YAML reader and the ``tf-refinery`` command.
It registers no hooks.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .command import CommandError, adopt_vault, refinery
from .digest_job import run_digest
from .explain import explain
from .model import HostModel
from .refine import refine
from .schedule import TOOLSET, HermesScheduler, sync_jobs
from .tools import DIGEST_TOOL, READ_TOOLS, as_json, schema

_LATER = "This comes with milestone M6 of Refinery. Nothing was stored or changed."
# Jobs that can be scheduled already, but whose skill or command does not exist yet.
_NOT_YET = frozenset({"ingest", "atlas", "mine"})


def _scorer(model: HostModel, task: str) -> Callable[[dict[str, Any], list[str]], dict[str, Any]]:
    return lambda brief, problems: model.ask(task, brief, problems)


def _answer(function: Callable[[str], str]) -> Callable[[str], str]:
    """Return a slash command handler that shows a failure as text."""

    def handle(raw_args: str) -> str:
        try:
            return function(raw_args)
        except CommandError as exc:
            return f"Refinery: {exc}"

    return handle


def _schedule(ctx: Any, raw_args: str) -> str:
    from hermes_constants import get_hermes_home

    if raw_args.strip():  # the jobs of another machine must not run here
        return "Usage: /refinery-schedule\nIt sets the jobs of the machine in REFINERY_MACHINE."
    wanted = refinery("jobs")
    scheduler = HermesScheduler(ctx.dispatch_tool, get_hermes_home() / "scripts")
    done = sync_jobs(wanted, scheduler)
    lines = [f"Jobs for {wanted['machine']}: {', '.join(done) or 'nothing to change'}."]
    early = [job["job"] for job in wanted["jobs"] if job["job"] in _NOT_YET]
    if early:
        lines.append(f"Scheduled, but not part of this version yet: {', '.join(early)}.")
    if not scheduler.running:
        lines.append("No job runs until the Hermes gateway runs: hermes gateway start")
    return "\n".join(lines)


def register(ctx: Any) -> None:
    """Register the tools and slash commands with Hermes."""
    adopt_vault()

    def digest(args: dict[str, Any], **context: Any) -> str:
        model = HostModel(ctx.llm)
        session = context.get("session_id")
        return as_json(
            lambda given: {
                "note": run_digest(
                    _scorer(model, "digest"),
                    since=given.get("since") or None,
                    model_name=lambda: model.name,
                    session=str(session) if session else None,
                )
                or "Nothing changed and nothing waits. No note was written."
            }
        )(args)

    name, description, properties = DIGEST_TOOL
    ctx.register_tool(name, TOOLSET, schema(name, description, properties, []), digest)
    for name, description, properties, required, function in READ_TOOLS:
        ctx.register_tool(
            name, TOOLSET, schema(name, description, properties, required), as_json(function)
        )

    commands: tuple[tuple[str, Callable[[str], str], str, str], ...] = (
        (
            "explain",
            lambda raw: explain(_scorer(HostModel(ctx.llm), "explain"), raw),
            "Explain a pull request or a file of a registered project",
            "[project] <pr:12 or file>",
        ),
        (
            "refine-note",
            lambda raw: refine(_scorer(HostModel(ctx.llm), "refine"), raw),
            "Rewrite the texts of a digest note",
            "<date or latest> [what to change]",
        ),
        ("feedback", lambda raw: _LATER, "Give feedback on a note (not available yet)", "<text>"),
        ("apply-proposals", lambda raw: _LATER, "Apply ticked proposals (not available yet)", ""),
        (
            "refinery-schedule",
            lambda raw: _schedule(ctx, raw),
            "Make the scheduled jobs of this machine match the deployment note",
            "",
        ),
    )
    for name, function, description, hint in commands:
        ctx.register_command(name, _answer(function), description=description, args_hint=hint)
