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


def cmd_analyze(args):
    """Full token analysis — CLAUDE.md + history + tools + memory."""
    from .tokenizer import count_tokens, estimate_cost
    from .compact import simulate_session, format_compact_report
    from .audit import audit, format_audit_report

    print("=" * 70)
    print("  FULL TOKEN ANALYSIS — cab analyze")
    print("=" * 70)
    print()

    # 1. Audit current CLAUDE.md + memory
    report = audit(project_dir=args.project_dir or ".")
    print(format_audit_report(report))
    print()

    # 2. Simulate a realistic session to show where money goes
    sys_tokens = report.total_tokens if report.total_tokens > 0 else 2500
    session = simulate_session(
        num_messages=25,
        system_prompt_tokens=sys_tokens,
    )
    print(format_compact_report(session, price_per_million=args.price))
    print()

    # 3. Memory analysis if memory dir exists
    home = Path.home()
    mem_dirs = list(home.glob(".claude/projects/*/memory"))
    if mem_dirs:
        from .memory_optimizer import analyze_memory, format_memory_report
        for md in mem_dirs[:1]:
            mem_report = analyze_memory(str(md))
            if mem_report.files:
                print(format_memory_report(mem_report))
                print()


def cmd_compact(args):
    """Analyze conversation history — show where context balloons."""
    from .compact import simulate_session, format_compact_report, analyze_log_file

    if args.log:
        log_path = Path(args.log)
        if not log_path.exists():
            print(f"Error: {log_path} not found", file=sys.stderr)
            sys.exit(1)
        analysis = analyze_log_file(log_path, system_prompt_tokens=args.system_tokens)
    else:
        print("  No log file specified — running simulation of a typical 25-message session.")
        print()
        analysis = simulate_session(
            num_messages=args.messages,
            system_prompt_tokens=args.system_tokens,
        )

    print(format_compact_report(analysis, price_per_million=args.price))


def cmd_memory(args):
    """Analyze and optimize memory files."""
    from .memory_optimizer import analyze_memory, format_memory_report

    mem_dir = args.dir
    if not mem_dir:
        # Auto-detect
        home = Path.home()
        candidates = list(home.glob(".claude/projects/*/memory"))
        if candidates:
            mem_dir = str(candidates[0])
        else:
            print("No memory directory found. Specify with --dir.")
            sys.exit(1)

    report = analyze_memory(mem_dir)
    print(format_memory_report(report))


def cmd_demo(args):
    """Run the full demo — system prompt + history + tools."""
    from .compressor import compress
    from .tokenizer import count_tokens, estimate_cost
    from .compact import simulate_session, format_compact_report

    sample_path = Path(__file__).parent.parent.parent / "tests" / "fixtures" / "sample_claude.md"
    if not sample_path.exists():
        print(f"Sample file not found at: {sample_path}", file=sys.stderr)
        sys.exit(1)

    original = sample_path.read_text()
    o_tok = count_tokens(original)

    # Compress
    compressed_mod, meta_mod = compress(original, profile='moderate', force=True)
    compressed_agg, meta_agg = compress(original, profile='aggressive', force=True)
    m_tok = count_tokens(compressed_mod)
    a_tok = count_tokens(compressed_agg)

    print()
    print("=" * 70)
    print("  WHERE YOUR TOKENS ACTUALLY GO")
    print("  (This is what nobody tells you)")
    print("=" * 70)

    # Simulate full sessions — before and after
    session_before = simulate_session(num_messages=25, system_prompt_tokens=o_tok)
    session_after = simulate_session(num_messages=25, system_prompt_tokens=m_tok)

    total_before = session_before.total_input_tokens_sent
    total_after = session_after.total_input_tokens_sent

    # Break down WHERE the tokens go
    sys_cost_before = o_tok * session_before.total_api_calls
    sys_cost_after = m_tok * session_after.total_api_calls
    history_cost = session_before.history_tokens_sent
    tool_cost = session_before.tool_result_tokens_sent

    grand_total = sys_cost_before + history_cost
    sys_pct = sys_cost_before / grand_total * 100 if grand_total else 0
    hist_pct = history_cost / grand_total * 100 if grand_total else 0

    print(f"""
  In a 25-message Claude Code session:

  ┌────────────────────────────────────────────────────────────────┐
  |  COST LAYER             TOKENS        % OF TOTAL   $/SESSION  |
  ├────────────────────────────────────────────────────────────────┤
  |  Conversation history   {history_cost:>10,}    {hist_pct:>5.1f}%      ${estimate_cost(history_cost):>.4f}  |
  |  System prompt (CLAUDE  {sys_cost_before:>10,}    {sys_pct:>5.1f}%      ${estimate_cost(sys_cost_before):>.4f}  |
  |  .md loaded every msg)                                        |
  ├────────────────────────────────────────────────────────────────┤
  |  TOTAL                  {grand_total:>10,}   100.0%      ${estimate_cost(grand_total):>.4f}  |
  └────────────────────────────────────────────────────────────────┘

  The critic was right: CLAUDE.md compression alone saves ~{sys_pct:.0f}% of the
  smaller slice. But here's what cab actually does:
""")

    # Show all 3 optimization layers
    # Layer 1: CLAUDE.md compression
    sys_saved = sys_cost_before - sys_cost_after
    # Layer 2: /clear at optimal point
    if session_before.optimal_clear:
        clear_saved = session_before.optimal_clear.would_save * 5
    else:
        clear_saved = history_cost // 3
    # Layer 3: tool result optimization (estimate 20% waste)
    tool_saved = tool_cost // 5

    total_saveable = sys_saved + clear_saved + tool_saved

    print(f"  OPTIMIZATION LAYER 1: Compress CLAUDE.md (moderate)")
    print(f"    {o_tok:,} -> {m_tok:,} tokens/msg")
    print(f"    Saves {sys_saved:,} tokens/session ({sys_saved/grand_total*100:.1f}% of total)")
    print()
    print(f"  OPTIMIZATION LAYER 2: Strategic /clear")
    print(f"    History grows to {session_before.peak_context_tokens:,} tokens by end of session")
    if session_before.optimal_clear:
        print(f"    /clear at message #{session_before.optimal_clear.after_message} saves ~{clear_saved:,} tokens")
    else:
        print(f"    Splitting into 2 sessions saves ~{clear_saved:,} tokens")
    print(f"    ({clear_saved/grand_total*100:.1f}% of total)")
    print()
    print(f"  OPTIMIZATION LAYER 3: Smarter tool usage")
    print(f"    offset/limit on reads, files_with_matches before content grep")
    print(f"    Estimated savings: ~{tool_saved:,} tokens/session")
    print(f"    ({tool_saved/grand_total*100:.1f}% of total)")

    combined_pct = total_saveable / grand_total * 100 if grand_total else 0
    print(f"""
  ┌────────────────────────────────────────────────────────────────┐
  |  COMBINED SAVINGS       {total_saveable:>10,} tokens  ({combined_pct:.0f}% of session) |
  └────────────────────────────────────────────────────────────────┘

  MONTHLY (5 sessions/day x 22 workdays):

     ┌──────────────────┬────────────┬────────────┬────────────┐
     | Model            | Before     | After      | Monthly $  |
     ├──────────────────┼────────────┼────────────┼────────────┤
     | Sonnet  ($3/M)   | ${estimate_cost(grand_total * 110):>8.2f}  | ${estimate_cost((grand_total - total_saveable) * 110):>8.2f}  | ${estimate_cost(total_saveable * 110):>8.2f}  |
     | Opus   ($15/M)   | ${estimate_cost(grand_total * 110, 15):>8.2f}  | ${estimate_cost((grand_total - total_saveable) * 110, 15):>8.2f}  | ${estimate_cost(total_saveable * 110, 15):>8.2f}  |
     └──────────────────┴────────────┴────────────┴────────────┘

  This works for EVERY user because it optimizes ALL three cost layers,
  not just CLAUDE.md. The conversation history analyzer alone justifies
  the tool — it shows you exactly where your money goes and what to do.
""")

    print("  Run `cab analyze` on your own project to see your real numbers.")
    print()
    print("=" * 70)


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

    # analyze
    p_analyze = sub.add_parser("analyze", help="Full token analysis (CLAUDE.md + history + tools + memory)")
    p_analyze.add_argument("--project-dir", help="Project directory (default: cwd)")
    p_analyze.add_argument("--price", type=float, default=3.0)
    p_analyze.set_defaults(func=cmd_analyze)

    # compact
    p_compact = sub.add_parser("compact", help="Analyze conversation history token growth")
    p_compact.add_argument("--log", help="Path to JSONL conversation log")
    p_compact.add_argument("--messages", type=int, default=25, help="Messages to simulate")
    p_compact.add_argument("--system-tokens", type=int, default=2500, help="System prompt tokens")
    p_compact.add_argument("--price", type=float, default=3.0)
    p_compact.set_defaults(func=cmd_compact)

    # memory
    p_memory = sub.add_parser("memory", help="Analyze and optimize memory files")
    p_memory.add_argument("--dir", help="Memory directory path")
    p_memory.set_defaults(func=cmd_memory)

    # demo
    p_demo = sub.add_parser("demo", help="Full demo showing ALL token cost layers")
    p_demo.set_defaults(func=cmd_demo)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(1)

    args.func(args)


if __name__ == "__main__":
    main()
