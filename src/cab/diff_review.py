"""Diff-based review for compression changes.

Shows exactly what was removed, rephrased, or collapsed.
Users accept/reject before any file is modified.
"""

from __future__ import annotations

import difflib
from typing import List, Tuple


def generate_diff(original: str, compressed: str,
                  filename: str = "CLAUDE.md") -> str:
    """Generate a unified diff between original and compressed text."""
    orig_lines = original.splitlines(keepends=True)
    comp_lines = compressed.splitlines(keepends=True)

    diff = difflib.unified_diff(
        orig_lines, comp_lines,
        fromfile=f"a/{filename} (original)",
        tofile=f"b/{filename} (compressed)",
        lineterm='',
    )
    return ''.join(diff)


def generate_side_by_side(original: str, compressed: str,
                          width: int = 80) -> str:
    """Generate a side-by-side comparison (for terminal display)."""
    orig_lines = original.splitlines()
    comp_lines = compressed.splitlines()

    half = width // 2 - 2
    header = f"{'ORIGINAL':<{half}} | {'COMPRESSED':<{half}}"
    separator = '-' * half + '-+-' + '-' * half

    lines = [header, separator]
    max_lines = max(len(orig_lines), len(comp_lines))

    for i in range(max_lines):
        left = orig_lines[i][:half] if i < len(orig_lines) else ''
        right = comp_lines[i][:half] if i < len(comp_lines) else ''
        lines.append(f"{left:<{half}} | {right}")

    return '\n'.join(lines)


def categorize_changes(original: str, compressed: str) -> dict:
    """Categorize what types of changes were made."""
    orig_lines = set(original.splitlines())
    comp_lines = set(compressed.splitlines())

    removed = orig_lines - comp_lines
    added = comp_lines - orig_lines

    categories = {
        "decoration_removed": 0,
        "filler_stripped": 0,
        "examples_removed": 0,
        "tables_collapsed": 0,
        "blanks_collapsed": 0,
        "other": 0,
    }

    import re
    for line in removed:
        stripped = line.strip()
        if not stripped:
            categories["blanks_collapsed"] += 1
        elif re.match(r'^[-*_]{3,}$', stripped):
            categories["decoration_removed"] += 1
        elif stripped.startswith('<!--'):
            categories["decoration_removed"] += 1
        elif '```' in stripped or stripped.startswith('//'):
            categories["examples_removed"] += 1
        elif stripped.startswith('|'):
            categories["tables_collapsed"] += 1
        else:
            # Check if a similar but shorter line exists in added
            found_match = False
            for added_line in added:
                if stripped[:20] in added_line or added_line[:20] in stripped:
                    categories["filler_stripped"] += 1
                    found_match = True
                    break
            if not found_match:
                categories["other"] += 1

    return categories


def format_report(original: str, compressed: str, token_diff: dict,
                  metadata: dict) -> str:
    """Format a full compression report."""
    changes = categorize_changes(original, compressed)

    lines = [
        "=" * 60,
        "  COMPRESSION REPORT",
        "=" * 60,
        "",
        f"  Profile:        {metadata.get('profile', 'unknown')}",
        f"  Nodes parsed:   {metadata.get('total_nodes', 0)}",
        f"  Nodes kept:     {metadata.get('nodes_kept', 0)}",
        f"  Nodes removed:  {metadata.get('nodes_removed', 0)}",
        f"  Nodes modified: {metadata.get('nodes_modified', 0)}",
        "",
        "-" * 60,
        "  TOKEN ANALYSIS (tiktoken cl100k_base)",
        "-" * 60,
        "",
        f"  Original:       {token_diff['original_tokens']:,} tokens",
        f"  Compressed:     {token_diff['compressed_tokens']:,} tokens",
        f"  Saved:          {token_diff['tokens_saved']:,} tokens ({token_diff['reduction_pct']}%)",
        "",
        f"  Per message:    -{token_diff['per_message_saved']:,} input tokens",
        f"  Per session:    -{token_diff['per_session_saved']:,} tokens (25 msgs)",
        f"  Per month:      -{token_diff['per_month_saved']:,} tokens (22d x 5 sessions)",
        "",
        "-" * 60,
        "  CHANGE BREAKDOWN",
        "-" * 60,
        "",
    ]

    for key, count in changes.items():
        if count > 0:
            label = key.replace('_', ' ').title()
            lines.append(f"  {label:<25} {count} lines")

    lines.extend(["", "=" * 60])
    return '\n'.join(lines)
