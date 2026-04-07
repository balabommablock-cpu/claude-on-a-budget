"""Token audit for Claude Code projects.

Finds all CLAUDE.md files, memory files, and skills loaded into context.
Counts real tokens (tiktoken) and calculates cost impact.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .tokenizer import count_tokens, estimate_cost


@dataclass
class FileAudit:
    path: str
    tokens: int
    lines: int
    category: str  # claude_md, memory, skill


@dataclass
class AuditReport:
    files: List[FileAudit]
    total_tokens: int
    claude_md_tokens: int
    memory_tokens: int
    skill_tokens: int
    per_message_cost: float
    per_session_cost: float
    per_month_cost: float
    recommendations: List[str]


def find_claude_files(project_dir: str) -> List[tuple]:
    """Find all CLAUDE.md files in the project hierarchy."""
    files = []
    project = Path(project_dir).resolve()

    # Project-level CLAUDE.md
    for name in ("CLAUDE.md", ".claude/CLAUDE.md"):
        p = project / name
        if p.exists():
            files.append((str(p), "claude_md"))

    # Walk up to find parent CLAUDE.md files
    current = project.parent
    for _ in range(5):  # max 5 levels up
        for name in ("CLAUDE.md",):
            p = current / name
            if p.exists():
                files.append((str(p), "claude_md"))
        current = current.parent
        if current == current.parent:
            break

    # User-level CLAUDE.md
    user_claude = Path.home() / ".claude" / "CLAUDE.md"
    if user_claude.exists():
        files.append((str(user_claude), "claude_md"))

    return files


def find_memory_files(project_dir: str) -> List[tuple]:
    """Find memory files."""
    files = []

    # Check common memory locations
    memory_dirs = [
        Path.home() / ".claude" / "memory",
        Path(project_dir) / ".claude" / "memory",
    ]

    # Also check project-specific memory in ~/.claude/projects/
    claude_projects = Path.home() / ".claude" / "projects"
    if claude_projects.exists():
        # Find project-specific directory
        project_path = str(Path(project_dir).resolve())
        safe_name = project_path.replace('/', '-').lstrip('-')
        project_memory = claude_projects / safe_name / "memory"
        if project_memory.exists():
            memory_dirs.append(project_memory)

    for mem_dir in memory_dirs:
        if mem_dir.exists():
            for f in mem_dir.glob("*.md"):
                files.append((str(f), "memory"))

    return files


def find_skill_files() -> List[tuple]:
    """Find installed skill files."""
    files = []
    skills_dir = Path.home() / ".claude" / "skills"
    if skills_dir.exists():
        for f in skills_dir.glob("*.md"):
            files.append((str(f), "skill"))
    return files


def audit(project_dir: str = ".", price_per_million: float = 3.0) -> AuditReport:
    """Run a full token audit on a Claude Code project."""
    project_dir = str(Path(project_dir).resolve())

    all_files = (
        find_claude_files(project_dir) +
        find_memory_files(project_dir) +
        find_skill_files()
    )

    file_audits: List[FileAudit] = []
    claude_md_tokens = 0
    memory_tokens = 0
    skill_tokens = 0

    for path, category in all_files:
        try:
            content = Path(path).read_text(errors='replace')
            tokens = count_tokens(content)
            lines = content.count('\n') + 1
        except (OSError, IOError):
            continue

        file_audits.append(FileAudit(
            path=path,
            tokens=tokens,
            lines=lines,
            category=category,
        ))

        if category == "claude_md":
            claude_md_tokens += tokens
        elif category == "memory":
            memory_tokens += tokens
        elif category == "skill":
            skill_tokens += tokens

    total = claude_md_tokens + memory_tokens + skill_tokens
    per_msg = estimate_cost(total, price_per_million)
    per_session = per_msg * 25
    per_month = per_session * 5 * 22

    # Generate recommendations
    recs = []
    if claude_md_tokens > 2000:
        recs.append(f"CLAUDE.md is {claude_md_tokens:,} tokens — run `cab compress` to reduce")
    if memory_tokens > 1000:
        recs.append(f"Memory files total {memory_tokens:,} tokens — prune stale entries")
    if skill_tokens > 500:
        recs.append(f"Skills total {skill_tokens:,} tokens — review necessity of each")
    if len([f for f in file_audits if f.category == "memory"]) > 10:
        recs.append("More than 10 memory files — consolidate or prune")
    if not recs:
        recs.append("Token usage looks healthy!")

    return AuditReport(
        files=file_audits,
        total_tokens=total,
        claude_md_tokens=claude_md_tokens,
        memory_tokens=memory_tokens,
        skill_tokens=skill_tokens,
        per_message_cost=per_msg,
        per_session_cost=per_session,
        per_month_cost=per_month,
        recommendations=recs,
    )


def format_audit_report(report: AuditReport) -> str:
    """Format audit results."""
    lines = [
        "=" * 60,
        "  TOKEN AUDIT (tiktoken cl100k_base)",
        "=" * 60,
        "",
    ]

    # Group files by category
    for category, label in [("claude_md", "CLAUDE.md files"), ("memory", "Memory files"), ("skill", "Skills")]:
        cat_files = [f for f in report.files if f.category == category]
        if cat_files:
            lines.append(f"  {label}:")
            for f in cat_files:
                short_path = f.path.replace(str(Path.home()), "~")
                lines.append(f"    {short_path}")
                lines.append(f"      {f.tokens:,} tokens, {f.lines} lines")
            lines.append("")

    lines.extend([
        "-" * 60,
        "  PER-MESSAGE OVERHEAD",
        "-" * 60,
        "",
        f"  CLAUDE.md:    {report.claude_md_tokens:,} tokens",
        f"  Memory:       {report.memory_tokens:,} tokens",
        f"  Skills:       {report.skill_tokens:,} tokens",
        f"  Total:        {report.total_tokens:,} tokens / message",
        "",
        "-" * 60,
        "  COST ESTIMATES (Sonnet @ $3/M input)",
        "-" * 60,
        "",
        f"  Per message:  ${report.per_message_cost:.4f}",
        f"  Per session:  ${report.per_session_cost:.4f} (25 messages)",
        f"  Per month:    ${report.per_month_cost:.2f} (22 days, 5 sessions/day)",
        "",
        "-" * 60,
        "  RECOMMENDATIONS",
        "-" * 60,
        "",
    ])

    for rec in report.recommendations:
        lines.append(f"  * {rec}")

    lines.extend(["", "=" * 60])
    return '\n'.join(lines)
