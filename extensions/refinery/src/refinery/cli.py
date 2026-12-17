"""Command-line interface for tf-refinery."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from refinery.claims import (
    ClaimsInputError,
    ClaimsToolError,
    EvidenceContext,
    check_claims,
    load_fact_sheet,
    load_records,
    safe_label,
    safe_os_error,
)
from refinery.collect import CollectorError, CollectorInputError, collect_github
from refinery.distill import (
    DistillInputError,
    distill_candidates,
    load_candidates,
)
from refinery.registry import RegistryError, load_projects
from refinery.summary import parse_summary
from refinery.vault import (
    VaultConflictError,
    VaultInputError,
    VaultSafetyError,
    attach_svg,
    write_note,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level tf-refinery argument parser."""
    parser = argparse.ArgumentParser(prog="tf-refinery")
    subparsers = parser.add_subparsers(dest="command", required=True)

    parse_cmd = subparsers.add_parser(
        "parse-summary",
        help="Parse a K1 summary from a file path or '-' for standard input.",
    )
    parse_cmd.add_argument("source", help="Path to a markdown file, or '-' for stdin.")

    p_proj = subparsers.add_parser("projects", help="List projects resolved for a machine.")
    p_proj.add_argument("--machine", default=None, help="Machine name from Deployment.md.")

    p_col = subparsers.add_parser("collect", help="Collect records from external sources.")
    p_gh = p_col.add_subparsers(dest="collect_command", required=True).add_parser(
        "github", help="Collect GitHub task records."
    )
    p_gh.add_argument("--project", required=True, help="Registered project name.")
    p_gh.add_argument("--since", default=None, help="UTC ISO-8601 cutoff timestamp.")

    p_claims = subparsers.add_parser("check-claims", help="Check claims in a draft markdown file.")
    p_claims.add_argument("draft", help="Path to the draft markdown file.")
    p_claims.add_argument("--facts", action="extend", nargs="+", required=True, help="Fact files.")
    p_claims.add_argument("--records", default=None, help="Optional refinery.records/1 file.")

    p_note = subparsers.add_parser("note", help="Write notes and SVG attachments to the vault.")
    note_sub = p_note.add_subparsers(dest="note_command", required=True)
    p_nw = note_sub.add_parser("write", help="Write a generated region into a vault note.")
    p_nw.add_argument("path", help="Relative path under <vault>/Refinery/.")
    p_nw.add_argument("--region", required=True, help="Generated region name.")
    p_nw.add_argument("content", help="Path to the region content file.")
    p_na = note_sub.add_parser("attach", help="Copy an SVG attachment into the vault.")
    p_na.add_argument("path", help="Relative path under <vault>/Refinery/.")
    p_na.add_argument("svg", help="Path to the source .svg file.")

    p_dist = subparsers.add_parser("distill", help="Route candidates into main, appendix, dropped.")
    p_dist.add_argument("candidates", help="Path to a refinery.candidates/1 JSON file.")
    p_dist.add_argument("--facts", action="extend", nargs="+", required=True, help="Fact files.")
    p_dist.add_argument("--records", default=None, help="Optional refinery.records/1 file.")
    return parser


def _read_source(source: str) -> str:
    if source == "-":
        if sys.stdin is None:
            raise OSError("standard input is closed")
        if hasattr(sys.stdin, "buffer"):
            return sys.stdin.buffer.read().decode("utf-8-sig")
        return sys.stdin.read().removeprefix("\ufeff")
    return Path(source).read_text(encoding="utf-8-sig")


def _resolve_vault() -> Path:
    raw = os.environ.get("REFINERY_VAULT", "").strip()
    if not raw:
        raise RegistryError("REFINERY_VAULT is not set")
    return Path(os.path.expanduser(raw))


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
    if args.command == "projects":
        try:
            vault = _resolve_vault()
            result = load_projects(vault, machine=args.machine)
        except RegistryError as exc:
            print(f"tf-refinery projects: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    if args.command == "collect" and args.collect_command == "github":
        raw_cache = os.environ.get("REFINERY_CACHE_DIR", "").strip()
        cache_dir = Path(os.path.expanduser(raw_cache)) if raw_cache else None
        try:
            vault = _resolve_vault()
            result = collect_github(vault, args.project, since=args.since, cache_dir=cache_dir)
        except (RegistryError, CollectorInputError) as exc:
            print(f"tf-refinery collect github: {exc}", file=sys.stderr)
            return 2
        except CollectorError as exc:
            print(f"tf-refinery collect github: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    if args.command == "check-claims":
        draft_path = Path(args.draft)
        try:
            try:
                draft_text = draft_path.read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise ClaimsInputError(
                    f"cannot read {safe_label(draft_path)}: {safe_os_error(exc)}"
                ) from exc
            except UnicodeDecodeError as exc:
                raise ClaimsInputError(
                    f"cannot read {safe_label(draft_path)}: invalid UTF-8 ({exc.reason})"
                ) from exc
            fact_pairs = [(load_fact_sheet(Path(p)), Path(p).resolve().parent) for p in args.facts]
            records = load_records(Path(args.records)) if args.records is not None else None
            sheets = [sheet for sheet, _ in fact_pairs]
            ctx = EvidenceContext(
                facts=sheets,
                records=records,
                base_dir=draft_path.resolve().parent,
                runs=None,
                fact_dirs=fact_pairs,
            )
            result = check_claims(
                draft_text,
                sheets,
                records,
                base_dir=draft_path.resolve().parent,
                fact_dirs=fact_pairs,
                _context=ctx,
            )
        except ClaimsInputError as exc:
            print(f"tf-refinery check-claims: {exc}", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"tf-refinery check-claims: {safe_os_error(exc)}", file=sys.stderr)
            return 2
        except UnicodeDecodeError as exc:
            print(f"tf-refinery check-claims: invalid UTF-8 ({exc.reason})", file=sys.stderr)
            return 2
        except ClaimsToolError as exc:
            print(f"tf-refinery check-claims: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0 if all(c["resolved"] for c in result["claims"]) else 1
    if args.command == "note" and args.note_command == "write":
        raw_state = os.environ.get("REFINERY_STATE_DIR", "").strip()
        state_dir = Path(os.path.expanduser(raw_state)) if raw_state else None
        try:
            vault = _resolve_vault()
            content_text = Path(args.content).read_text(encoding="utf-8-sig")
        except (RegistryError, OSError, UnicodeDecodeError) as exc:
            print(f"tf-refinery note write: {exc}", file=sys.stderr)
            return 2
        try:
            result = write_note(vault, args.path, args.region, content_text, state_dir=state_dir)
        except VaultSafetyError as exc:
            print(f"tf-refinery note write: {exc}", file=sys.stderr)
            return 3
        except VaultInputError as exc:
            print(f"tf-refinery note write: {exc}", file=sys.stderr)
            return 2
        except (VaultConflictError, OSError) as exc:
            print(f"tf-refinery note write: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    if args.command == "note" and args.note_command == "attach":
        raw_state = os.environ.get("REFINERY_STATE_DIR", "").strip()
        state_dir = Path(os.path.expanduser(raw_state)) if raw_state else None
        try:
            vault = _resolve_vault()
            result = attach_svg(vault, args.path, Path(args.svg), state_dir=state_dir)
        except VaultSafetyError as exc:
            print(f"tf-refinery note attach: {exc}", file=sys.stderr)
            return 3
        except (RegistryError, VaultInputError) as exc:
            print(f"tf-refinery note attach: {exc}", file=sys.stderr)
            return 2
        except (VaultConflictError, OSError) as exc:
            print(f"tf-refinery note attach: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    if args.command == "distill":
        candidates_path = Path(args.candidates)
        try:
            candidates_doc = load_candidates(candidates_path)
            fact_pairs = [(load_fact_sheet(Path(p)), Path(p).resolve().parent) for p in args.facts]
            records = load_records(Path(args.records)) if args.records is not None else None
            sheets = [sheet for sheet, _ in fact_pairs]
            ctx = EvidenceContext(
                facts=sheets,
                records=records,
                base_dir=candidates_path.resolve().parent,
                runs=None,
                fact_dirs=fact_pairs,
            )
            result = distill_candidates(
                candidates_doc,
                sheets,
                records,
                base_dir=candidates_path.resolve().parent,
                fact_dirs=fact_pairs,
                _context=ctx,
                _candidates_validated=True,
            )
        except (DistillInputError, ClaimsInputError, UnicodeError) as exc:
            print(f"tf-refinery distill: {exc}", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"tf-refinery distill: {exc.strerror or type(exc).__name__}", file=sys.stderr)
            return 2
        except ClaimsToolError as exc:
            print(f"tf-refinery distill: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    return 2
