"""CLI entry point for claude-on-a-budget."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def cmd_compress(args):
    """Compress a CLAUDE.md file."""
    from .compressor import compress, is_already_compressed
    from .tokenizer import token_diff
    from .diff_review import generate_diff, format_report

    path = Path(args.file).resolve()
    if not path.exists():
        print(f"Error: {path} not found", file=sys.stderr)
        sys.exit(1)

    original = path.read_text()

    # Check idempotency
    if not args.force and is_already_compressed(original):
        print("File already compressed (cab marker found). Use --force to re-compress.")
        sys.exit(0)

    compressed, metadata = compress(
        original,
        profile=args.profile,
        force=args.force,
    )

    if metadata.get("skipped"):
        print("Skipped: file already compressed.")
        sys.exit(0)

    # Token analysis
    diff_info = token_diff(original, compressed)

    # Always show the report
    report = format_report(original, compressed, diff_info, metadata)
    print(report)
    print()

    if args.diff or args.dry_run:
        diff_text = generate_diff(original, compressed, path.name)
        print(diff_text)

    if args.dry_run:
        print("\n  [DRY RUN] No files modified.")
        return

    if args.apply:
        # Create backup
        if not args.no_backup:
            backup_path = path.with_suffix('.original.md')
            backup_path.write_text(original)
            print(f"\n  Backup saved to: {backup_path}")

        path.write_text(compressed)
        print(f"  Compressed file written to: {path}")
    else:
        # Show diff and ask
        if not args.diff:
            diff_text = generate_diff(original, compressed, path.name)
            print(diff_text)
        print(f"\n  To apply: cab compress {args.file} --apply")


def cmd_audit(args):
    """Audit token usage."""
    from .audit import audit, format_audit_report

    report = audit(
        project_dir=args.project_dir or ".",
        price_per_million=args.price,
    )
    print(format_audit_report(report))


def cmd_regression(args):
    """Run behavioral regression tests."""
    from .regression import run_regression, format_regression_report, regression_to_json
    from .compressor import compress

    path = Path(args.file).resolve()
    if not path.exists():
        print(f"Error: {path} not found", file=sys.stderr)
        sys.exit(1)

    original = path.read_text()

    # If file is already compressed, we need the original
    backup = path.with_suffix('.original.md')
    if backup.exists() and is_already_compressed(original):
        original_text = backup.read_text()
        compressed_text = original
    else:
        original_text = original
        compressed_text, _ = compress(original, profile=args.profile)

    print("Running behavioral regression tests...")
    print(f"Model: {args.model}")
    print(f"Prompts: {args.prompts or 'all canonical (10)'}")
    print()

    results = run_regression(
        original_text,
        compressed_text,
        model=args.model,
    )

    report = format_regression_report(results)
    print(report)

    if args.output:
        Path(args.output).write_text(regression_to_json(results))
        print(f"\nJSON results saved to: {args.output}")


def cmd_profile(args):
    """Profile real Claude Code sessions."""
    from .profiler import find_session_logs, profile_session, format_profile_report

    logs = find_session_logs(args.project_dir)

    if not logs:
        print("No Claude Code session logs found.")
        print("Looked in: ~/.claude/projects/")
        sys.exit(1)

    limit = args.limit or 1
    print(f"Found {len(logs)} session log(s). Profiling latest {limit}.\n")

    for log_path in logs[:limit]:
        try:
            profile = profile_session(log_path)
            print(format_profile_report(profile))
            print()
        except Exception as e:
            print(f"  Error profiling {log_path.name}: {e}")


def cmd_restore(args):
    """Restore CLAUDE.md from backup."""
    path = Path(args.file).resolve()
    backup = path.with_suffix('.original.md')

    if not backup.exists():
        print(f"No backup found at: {backup}", file=sys.stderr)
        sys.exit(1)

    original = backup.read_text()
    path.write_text(original)
    backup.unlink()
    print(f"Restored {path} from backup.")


def cmd_demo(args):
    """Run a compression demo on a sample CLAUDE.md."""
    from .compressor import compress
    from .tokenizer import token_diff, count_tokens, estimate_cost
    from .diff_review import generate_diff, format_report

    sample_path = Path(__file__).parent.parent.parent / "tests" / "fixtures" / "sample_claude.md"
    if not sample_path.exists():
        print(f"Sample file not found at: {sample_path}", file=sys.stderr)
        sys.exit(1)

    original = sample_path.read_text()

    print("=" * 60)
    print("  CLAUDE-ON-A-BUDGET DEMO")
    print("=" * 60)
    print()
    print(f"  Source: {sample_path.name}")
    print(f"  Original tokens: {count_tokens(original):,} (tiktoken cl100k_base)")
    print()

    for profile_name in ["conservative", "moderate", "aggressive"]:
        compressed, metadata = compress(original, profile=profile_name, force=True)
        diff_info = token_diff(original, compressed)
        savings_month = estimate_cost(diff_info["per_month_saved"])

        print(f"  [{profile_name.upper()}]")
        print(f"    Tokens: {diff_info['original_tokens']:,} -> {diff_info['compressed_tokens']:,}")
        print(f"    Saved:  {diff_info['tokens_saved']:,} tokens/msg ({diff_info['reduction_pct']}%)")
        print(f"    Monthly savings: ${savings_month:.2f}")
        print(f"    Nodes removed: {metadata['nodes_removed']}, modified: {metadata['nodes_modified']}")
        print()

    # Show diff for moderate profile
    compressed, metadata = compress(original, profile="moderate", force=True)
    print("-" * 60)
    print("  DIFF (moderate profile)")
    print("-" * 60)
    print()
    print(generate_diff(original, compressed, "CLAUDE.md"))


def is_already_compressed(text):
    from .compressor import is_already_compressed as _check
    return _check(text)


def main():
    parser = argparse.ArgumentParser(
        prog="cab",
        description="claude-on-a-budget: Token compression for Claude Code",
    )
    sub = parser.add_subparsers(dest="command")

    # compress
    p_compress = sub.add_parser("compress", help="Compress a CLAUDE.md file")
    p_compress.add_argument("file", help="Path to CLAUDE.md")
    p_compress.add_argument("--profile", choices=["conservative", "moderate", "aggressive"],
                            help="Compression profile (default: auto-detect)")
    p_compress.add_argument("--apply", action="store_true", help="Apply compression to file")
    p_compress.add_argument("--diff", action="store_true", help="Show unified diff")
    p_compress.add_argument("--dry-run", action="store_true", help="Preview only, no changes")
    p_compress.add_argument("--no-backup", action="store_true", help="Skip backup creation")
    p_compress.add_argument("--force", action="store_true", help="Force re-compression")
    p_compress.set_defaults(func=cmd_compress)

    # audit
    p_audit = sub.add_parser("audit", help="Audit token usage")
    p_audit.add_argument("--project-dir", help="Project directory (default: cwd)")
    p_audit.add_argument("--price", type=float, default=3.0,
                         help="Price per million input tokens (default: 3.0)")
    p_audit.set_defaults(func=cmd_audit)

    # regression
    p_reg = sub.add_parser("regression", help="Run behavioral regression tests")
    p_reg.add_argument("file", help="Path to CLAUDE.md")
    p_reg.add_argument("--profile", choices=["conservative", "moderate", "aggressive"])
    p_reg.add_argument("--model", default="claude-sonnet-4-20250514")
    p_reg.add_argument("--prompts", type=int, help="Number of test prompts to run")
    p_reg.add_argument("--output", help="Save JSON results to file")
    p_reg.set_defaults(func=cmd_regression)

    # profile
    p_profile = sub.add_parser("profile", help="Profile real Claude Code sessions")
    p_profile.add_argument("--project-dir", help="Project directory")
    p_profile.add_argument("--limit", type=int, default=1, help="Sessions to profile")
    p_profile.set_defaults(func=cmd_profile)

    # restore
    p_restore = sub.add_parser("restore", help="Restore CLAUDE.md from backup")
    p_restore.add_argument("file", help="Path to compressed CLAUDE.md")
    p_restore.set_defaults(func=cmd_restore)

    # demo
    p_demo = sub.add_parser("demo", help="Run compression demo on sample file")
    p_demo.set_defaults(func=cmd_demo)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == "__main__":
    main()
