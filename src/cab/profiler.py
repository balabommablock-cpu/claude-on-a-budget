"""Real Claude Code session profiler.

Parses actual conversation logs from ~/.claude/projects/ to measure
real token usage, identify inflection points, and show spend breakdown.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from .tokenizer import count_tokens


@dataclass
class MessageStats:
    role: str
    token_count: int
    cumulative_tokens: int
    message_index: int


@dataclass
class SessionProfile:
    session_id: str
    total_messages: int
    total_tokens: int
    system_prompt_tokens: int
    user_tokens: int
    assistant_tokens: int
    tool_result_tokens: int
    messages: List[MessageStats]
    inflection_point: Optional[int]  # message index where history > system prompt


def find_session_logs(project_dir: Optional[str] = None) -> List[Path]:
    """Find Claude Code conversation log files."""
    search_dirs = []

    # ~/.claude/projects/ contains project-specific logs
    claude_dir = Path.home() / ".claude" / "projects"
    if claude_dir.exists():
        search_dirs.append(claude_dir)

    # If a project dir is specified, look for .claude/ inside it
    if project_dir:
        local_claude = Path(project_dir) / ".claude"
        if local_claude.exists():
            search_dirs.append(local_claude)

    log_files = []
    for search_dir in search_dirs:
        for f in search_dir.rglob("*.jsonl"):
            log_files.append(f)
        for f in search_dir.rglob("*.json"):
            if f.name != "settings.json" and f.name != "config.json":
                log_files.append(f)

    # Sort by modification time, newest first
    log_files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return log_files


def _parse_jsonl(path: Path) -> List[dict]:
    """Parse a JSONL conversation log."""
    messages = []
    with open(path, 'r', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                messages.append(msg)
            except json.JSONDecodeError:
                continue
    return messages


def _extract_text(content) -> str:
    """Extract text from various message content formats."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(item.get("text", ""))
                elif item.get("type") == "tool_result":
                    parts.append(str(item.get("content", "")))
                elif item.get("type") == "tool_use":
                    parts.append(json.dumps(item.get("input", {})))
            elif isinstance(item, str):
                parts.append(item)
        return '\n'.join(parts)
    return str(content)


def profile_session(log_path: Path) -> SessionProfile:
    """Profile a single conversation session."""
    messages = _parse_jsonl(log_path)

    stats: List[MessageStats] = []
    cumulative = 0
    system_tokens = 0
    user_tokens = 0
    assistant_tokens = 0
    tool_tokens = 0

    for i, msg in enumerate(messages):
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        text = _extract_text(content)
        tokens = count_tokens(text) if text else 0
        cumulative += tokens

        if role == "system":
            system_tokens += tokens
        elif role == "user":
            user_tokens += tokens
        elif role == "assistant":
            assistant_tokens += tokens
        elif role in ("tool", "tool_result"):
            tool_tokens += tokens

        stats.append(MessageStats(
            role=role,
            token_count=tokens,
            cumulative_tokens=cumulative,
            message_index=i,
        ))

    # Find inflection point: where cumulative history > system prompt cost
    inflection = None
    history_cost = 0
    for i, s in enumerate(stats):
        if s.role != "system":
            history_cost += s.token_count
        if history_cost > system_tokens and inflection is None:
            inflection = i

    return SessionProfile(
        session_id=log_path.stem,
        total_messages=len(messages),
        total_tokens=cumulative,
        system_prompt_tokens=system_tokens,
        user_tokens=user_tokens,
        assistant_tokens=assistant_tokens,
        tool_result_tokens=tool_tokens,
        messages=stats,
        inflection_point=inflection,
    )


def format_profile_report(profile: SessionProfile) -> str:
    """Format a session profile into a readable report."""
    lines = [
        "=" * 60,
        "  SESSION PROFILE",
        "=" * 60,
        "",
        f"  Session:          {profile.session_id}",
        f"  Messages:         {profile.total_messages}",
        f"  Total tokens:     {profile.total_tokens:,}",
        "",
        "-" * 60,
        "  TOKEN BREAKDOWN",
        "-" * 60,
        "",
        f"  System prompt:    {profile.system_prompt_tokens:,} tokens"
        f" ({profile.system_prompt_tokens / max(profile.total_tokens, 1) * 100:.1f}%)",
        f"  User messages:    {profile.user_tokens:,} tokens"
        f" ({profile.user_tokens / max(profile.total_tokens, 1) * 100:.1f}%)",
        f"  Assistant output: {profile.assistant_tokens:,} tokens"
        f" ({profile.assistant_tokens / max(profile.total_tokens, 1) * 100:.1f}%)",
        f"  Tool results:     {profile.tool_result_tokens:,} tokens"
        f" ({profile.tool_result_tokens / max(profile.total_tokens, 1) * 100:.1f}%)",
        "",
    ]

    if profile.inflection_point is not None:
        lines.extend([
            "-" * 60,
            "  INFLECTION POINT",
            "-" * 60,
            "",
            f"  At message #{profile.inflection_point}, conversation history",
            f"  exceeds system prompt cost. This is your optimal /clear point.",
            "",
        ])

    # Token growth chart (simple ASCII)
    if profile.messages:
        lines.extend([
            "-" * 60,
            "  TOKEN GROWTH",
            "-" * 60,
            "",
        ])
        max_tokens = max(s.cumulative_tokens for s in profile.messages)
        chart_width = 40
        step = max(1, len(profile.messages) // 20)
        for i in range(0, len(profile.messages), step):
            s = profile.messages[i]
            bar_len = int(s.cumulative_tokens / max(max_tokens, 1) * chart_width)
            bar = '#' * bar_len
            lines.append(f"  msg {s.message_index:3d} | {bar} {s.cumulative_tokens:,}")
        lines.append("")

    lines.append("=" * 60)
    return '\n'.join(lines)
