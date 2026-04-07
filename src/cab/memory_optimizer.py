"""Memory file optimizer.

Claude Code memory files (~/.claude/projects/*/memory/) accumulate over time.
Many become stale, redundant, or bloated. This module analyzes and compresses them.

Memory is loaded on EVERY message, same as CLAUDE.md. 15 stale memory files
at 100 tokens each = 1,500 tokens/msg = 37,500 tokens/session wasted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple
from datetime import datetime

from .tokenizer import count_tokens
from .compressor import compress, _strip_filler


@dataclass
class MemoryFile:
    path: str
    name: str
    tokens: int
    lines: int
    memory_type: str         # user, feedback, project, reference
    age_signal: str          # fresh, aging, stale
    redundancy: float        # 0.0-1.0, overlap with other memory files
    recommendation: str      # keep, compress, merge, delete
    compressed_tokens: int   # tokens after compression
    savings: int


@dataclass
class MemoryReport:
    files: List[MemoryFile]
    total_tokens: int
    total_after: int
    total_savings: int
    per_message_savings: int
    per_session_savings: int
    per_month_savings: int
    recommendations: List[str]


def _parse_frontmatter(content: str) -> dict:
    """Parse YAML-like frontmatter from a memory file."""
    fm = {}
    if content.startswith('---'):
        end = content.find('---', 3)
        if end > 0:
            block = content[3:end]
            for line in block.strip().split('\n'):
                if ':' in line:
                    key, val = line.split(':', 1)
                    fm[key.strip()] = val.strip()
    return fm


def _detect_staleness(content: str, fm: dict) -> str:
    """Detect if a memory file is likely stale."""
    # Check for date references
    date_patterns = [
        r'20\d{2}-\d{2}-\d{2}',  # ISO dates
        r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+\d{1,2}',
    ]
    dates_found = []
    for pat in date_patterns:
        matches = re.findall(pat, content)
        dates_found.extend(matches)

    # If there are dates and they're old, it's stale
    # (heuristic — we can't know the current date reliably)

    # Check for temporal language suggesting staleness
    stale_signals = [
        r'\b(last week|last month|yesterday|this morning|today)\b',
        r'\b(sprint \d|Q[1-4] 20\d{2}|v\d+\.\d+)\b',
        r'\b(WIP|in progress|working on|currently)\b',
    ]
    stale_count = 0
    for pat in stale_signals:
        if re.search(pat, content, re.I):
            stale_count += 1

    if stale_count >= 2:
        return "stale"
    elif stale_count == 1:
        return "aging"
    return "fresh"


def _compute_redundancy(content: str, all_contents: List[str]) -> float:
    """Compute how much of this file's content overlaps with others."""
    if not all_contents:
        return 0.0

    words = set(content.lower().split())
    if not words:
        return 0.0

    max_overlap = 0.0
    for other in all_contents:
        other_words = set(other.lower().split())
        if other_words == words:
            continue  # skip self
        overlap = len(words & other_words) / len(words)
        max_overlap = max(max_overlap, overlap)

    return max_overlap


def _recommend(mem: MemoryFile) -> str:
    """Decide what to do with a memory file."""
    if mem.age_signal == "stale":
        return "delete"
    if mem.redundancy > 0.7:
        return "merge"
    if mem.tokens > 150 and mem.savings > 30:
        return "compress"
    return "keep"


def analyze_memory(memory_dir: str) -> MemoryReport:
    """Analyze all memory files in a directory."""
    mem_path = Path(memory_dir)
    if not mem_path.exists():
        return MemoryReport([], 0, 0, 0, 0, 0, 0, ["No memory directory found."])

    md_files = list(mem_path.glob("*.md"))
    if not md_files:
        return MemoryReport([], 0, 0, 0, 0, 0, 0, ["No memory files found."])

    # Read all contents
    file_contents = {}
    for f in md_files:
        if f.name == "MEMORY.md":
            continue  # skip index
        try:
            file_contents[str(f)] = f.read_text(errors='replace')
        except OSError:
            continue

    all_texts = list(file_contents.values())
    results: List[MemoryFile] = []

    for path_str, content in file_contents.items():
        fm = _parse_frontmatter(content)
        tokens = count_tokens(content)
        lines = content.count('\n') + 1
        mem_type = fm.get('type', 'unknown')

        # Compress it
        # Strip filler from the body (after frontmatter)
        body_start = content.find('---', 3)
        if body_start > 0:
            body_end = body_start + 3
            body = content[body_end:].strip()
        else:
            body = content

        compressed_body = _strip_filler(body)
        compressed_tokens = count_tokens(compressed_body) + count_tokens(content[:body_start + 3] if body_start > 0 else "")

        staleness = _detect_staleness(content, fm)
        redundancy = _compute_redundancy(content, all_texts)
        savings = tokens - compressed_tokens

        mem = MemoryFile(
            path=path_str,
            name=Path(path_str).name,
            tokens=tokens,
            lines=lines,
            memory_type=mem_type,
            age_signal=staleness,
            redundancy=round(redundancy, 2),
            recommendation="",
            compressed_tokens=compressed_tokens,
            savings=savings,
        )
        mem.recommendation = _recommend(mem)
        results.append(mem)

    # Sort: delete first, then merge, compress, keep
    priority = {"delete": 0, "merge": 1, "compress": 2, "keep": 3}
    results.sort(key=lambda m: priority.get(m.recommendation, 4))

    total = sum(m.tokens for m in results)
    total_after = sum(
        0 if m.recommendation == "delete" else m.compressed_tokens
        for m in results
    )
    total_savings = total - total_after

    recs = []
    delete_count = sum(1 for m in results if m.recommendation == "delete")
    merge_count = sum(1 for m in results if m.recommendation == "merge")
    compress_count = sum(1 for m in results if m.recommendation == "compress")

    if delete_count:
        recs.append(f"Delete {delete_count} stale memory file(s)")
    if merge_count:
        recs.append(f"Merge {merge_count} redundant memory file(s)")
    if compress_count:
        recs.append(f"Compress {compress_count} bloated memory file(s)")
    if not recs:
        recs.append("Memory files look healthy!")

    return MemoryReport(
        files=results,
        total_tokens=total,
        total_after=total_after,
        total_savings=total_savings,
        per_message_savings=total_savings,
        per_session_savings=total_savings * 25,
        per_month_savings=total_savings * 25 * 5 * 22,
        recommendations=recs,
    )


def format_memory_report(report: MemoryReport) -> str:
    """Format memory analysis report."""
    lines = [
        "=" * 70,
        "  MEMORY FILE ANALYSIS",
        "=" * 70,
        "",
        f"  Files found:       {len(report.files)}",
        f"  Total tokens:      {report.total_tokens:,}",
        f"  After cleanup:     {report.total_after:,}",
        f"  Savings:           {report.total_savings:,} tokens/msg",
        f"  Per session:       {report.per_session_savings:,} tokens",
        f"  Per month:         {report.per_month_savings:,} tokens",
        "",
        "-" * 70,
        "  FILE BREAKDOWN",
        "-" * 70,
        "",
    ]

    for m in report.files:
        icon = {"delete": "DEL", "merge": "MRG", "compress": "CMP", "keep": "OK "}
        lines.append(f"  [{icon.get(m.recommendation, '?  ')}] {m.name}")
        lines.append(f"        {m.tokens} tokens | {m.age_signal} | {m.memory_type} | overlap: {m.redundancy:.0%}")
        if m.recommendation == "delete":
            lines.append(f"        -> Delete: saves {m.tokens} tokens/msg")
        elif m.recommendation == "compress":
            lines.append(f"        -> Compress: {m.tokens} -> {m.compressed_tokens} (saves {m.savings})")
        elif m.recommendation == "merge":
            lines.append(f"        -> Merge with similar file (overlap: {m.redundancy:.0%})")
        lines.append("")

    if report.recommendations:
        lines.extend([
            "-" * 70,
            "  RECOMMENDATIONS",
            "-" * 70,
            "",
        ])
        for rec in report.recommendations:
            lines.append(f"  * {rec}")
        lines.append("")

    lines.append("=" * 70)
    return '\n'.join(lines)
