"""Command-line interface for tf-refinery."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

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


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the tf-refinery CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "parse-summary":
        try:
            parse_summary("")
        except NotImplementedError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    return 2
