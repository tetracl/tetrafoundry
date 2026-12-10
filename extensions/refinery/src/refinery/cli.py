"""Command-line interface for tf-refinery."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from refinery.claims import check_claims
from refinery.collect import collect_github
from refinery.distill import distill_candidates
from refinery.registry import load_projects
from refinery.summary import parse_summary
from refinery.vault import attach_svg, write_note


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level tf-refinery argument parser."""
    parser = argparse.ArgumentParser(prog="tf-refinery")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parse_cmd = subparsers.add_parser(
        "parse-summary",
        help="Parse a K1 summary from a file path or '-' for standard input.",
    )
    parse_cmd.add_argument("source", help="Path to a markdown file, or '-' for stdin.")

    projects_cmd = subparsers.add_parser(
        "projects",
        help="List registered projects with paths resolved for the selected machine.",
    )
    projects_cmd.add_argument("--machine", default=None, help="Machine name from Deployment.md.")

    collect_cmd = subparsers.add_parser("collect", help="Collect records from external sources.")
    collect_sub = collect_cmd.add_subparsers(dest="collect_command", required=True)
    collect_gh = collect_sub.add_parser("github", help="Collect GitHub task records.")
    collect_gh.add_argument("--project", required=True, help="Registered project name.")
    collect_gh.add_argument("--since", default=None, help="UTC ISO-8601 cutoff timestamp.")

    claims_cmd = subparsers.add_parser(
        "check-claims",
        help="Check numbers, evidence handles, and comparison words in a draft.",
    )
    claims_cmd.add_argument("draft", help="Path to the draft markdown file.")
    claims_cmd.add_argument(
        "--facts", action="extend", nargs="+", required=True, help="Fact sheet JSON file(s)."
    )
    claims_cmd.add_argument("--records", default=None, help="Optional refinery.records/1 file.")

    note_cmd = subparsers.add_parser("note", help="Write notes and SVG attachments to the vault.")
    note_sub = note_cmd.add_subparsers(dest="note_command", required=True)
    note_write = note_sub.add_parser("write", help="Write a generated region into a vault note.")
    note_write.add_argument("path", help="Relative path under <vault>/Refinery/.")
    note_write.add_argument("--region", required=True, help="Generated region name.")
    note_write.add_argument("content", help="Path to the region content file.")

    note_attach = note_sub.add_parser("attach", help="Copy an SVG attachment into the vault.")
    note_attach.add_argument("path", help="Relative path under <vault>/Refinery/.")
    note_attach.add_argument("svg", help="Path to the source .svg file.")

    distill_cmd = subparsers.add_parser(
        "distill",
        help="Deterministically route candidate points into main, appendix, and dropped.",
    )
    distill_cmd.add_argument("candidates", help="Path to a refinery.candidates/1 JSON file.")
    distill_cmd.add_argument(
        "--facts", action="extend", nargs="+", required=True, help="Fact sheet JSON file(s)."
    )
    distill_cmd.add_argument("--records", default=None, help="Optional refinery.records/1 file.")

    return parser


def _read_source(source: str) -> str:
    if source == "-":
        if sys.stdin is None:
            raise OSError("standard input is closed")
        if hasattr(sys.stdin, "buffer"):
            return sys.stdin.buffer.read().decode("utf-8-sig")
        return sys.stdin.read().removeprefix("\ufeff")
    return Path(source).read_text(encoding="utf-8-sig")


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the tf-refinery CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "parse-summary":
        try:
            text = _read_source(args.source)
        except (OSError, UnicodeDecodeError) as exc:
            print(f"tf-refinery parse-summary: cannot read {args.source}: {exc}", file=sys.stderr)
            return 2
        result = parse_summary(text)
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    try:
        if args.command == "projects":
            load_projects(Path(), machine=args.machine)
        elif args.command == "collect" and args.collect_command == "github":
            collect_github(Path(), args.project, since=args.since)
        elif args.command == "check-claims":
            check_claims("", [])
        elif args.command == "note" and args.note_command == "write":
            write_note(Path(), args.path, args.region, "")
        elif args.command == "note" and args.note_command == "attach":
            attach_svg(Path(), args.path, Path(args.svg))
        elif args.command == "distill":
            distill_candidates({}, [])
        else:
            return 2
    except NotImplementedError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0
