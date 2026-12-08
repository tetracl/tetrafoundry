"""Command-line interface for tf-refinery."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from refinery.summary import parse_summary


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level tf-refinery argument parser."""
    parser = argparse.ArgumentParser(prog="tf-refinery")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parse_cmd = subparsers.add_parser(
        "parse-summary",
        help="Parse a K1 summary from a file path or '-' for standard input.",
    )
    parse_cmd.add_argument("source", help="Path to a markdown file, or '-' for stdin.")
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
    return 2
