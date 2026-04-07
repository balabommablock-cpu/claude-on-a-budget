"""Tool result waste detector.

Tool calls (file reads, grep, etc.) dump tokens into context and stay there
for the entire conversation. One careless `Read` of a 2000-line file adds
~6,000 tokens that persist across every subsequent API call.

This module identifies patterns of wasteful tool usage and quantifies savings.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from .tokenizer import count_tokens


@dataclass
class ToolCall:
    index: int
    tool_name: str
    input_summary: str
    result_tokens: int
    is_wasteful: bool
    waste_type: str
    savings_possible: int
    suggestion: str


@dataclass
class ToolAnalysis:
    total_tool_calls: int
    total_tool_tokens: int
    wasteful_calls: int
    total_waste: int
    calls: List[ToolCall]
    patterns: List[str]      # recurring waste patterns
    per_session_waste: int   # waste amplified across remaining messages


# Waste detection rules
def _analyze_read(input_data: dict, result_text: str, result_tokens: int) -> Tuple[bool, str, int, str]:
    """Analyze a Read tool call for waste."""
    file_path = input_data.get("file_path", input_data.get("file", ""))
    has_offset = "offset" in input_data
    has_limit = "limit" in input_data
    line_count = result_text.count('\n')

    if line_count > 200 and not has_offset and not has_limit:
        savings = result_tokens - 500  # reading 100 lines would suffice
        return (
            True,
            "full_file_read",
            max(savings, 0),
            f"Read {line_count} lines without offset/limit. Use offset+limit to read only what you need.",
        )

    if result_tokens > 1500 and has_limit and input_data.get("limit", 0) > 500:
        savings = result_tokens - 400
        return (
            True,
            "oversized_limit",
            max(savings, 0),
            f"Read with limit={input_data.get('limit')} — too generous. Start with 50-100 lines.",
        )

    return False, "", 0, ""


def _analyze_grep(input_data: dict, result_text: str, result_tokens: int) -> Tuple[bool, str, int, str]:
    """Analyze a Grep tool call for waste."""
    output_mode = input_data.get("output_mode", "files_with_matches")

    if output_mode == "content" and result_tokens > 800:
        return (
            True,
            "grep_content_dump",
            result_tokens - 200,
            "Grep in content mode dumped too much. Use files_with_matches first, then read specific files.",
        )

    if not input_data.get("glob") and not input_data.get("type") and not input_data.get("path"):
        if result_tokens > 300:
            return (
                True,
                "unscoped_grep",
                result_tokens - 100,
                "Grep without file type/glob/path filter. Scope your search to reduce results.",
            )

    return False, "", 0, ""


def _analyze_bash(input_data: dict, result_text: str, result_tokens: int) -> Tuple[bool, str, int, str]:
    """Analyze a Bash tool call for waste."""
    command = input_data.get("command", "")

    # cat/head/tail when Read should be used
    if re.match(r'^(cat|head|tail|less)\s', command):
        return (
            True,
            "bash_read",
            result_tokens // 2,
            f"Used Bash '{command.split()[0]}' instead of Read tool. Read is more efficient.",
        )

    # grep via bash when Grep tool exists
    if re.match(r'^(grep|rg|ag)\s', command):
        return (
            True,
            "bash_grep",
            result_tokens // 3,
            f"Used Bash '{command.split()[0]}' instead of Grep tool.",
        )

    # find when Glob exists
    if re.match(r'^find\s', command):
        return (
            True,
            "bash_find",
            result_tokens // 3,
            "Used Bash 'find' instead of Glob tool.",
        )

    # Commands with massive output
    if result_tokens > 2000:
        return (
            True,
            "verbose_command",
            result_tokens - 500,
            f"Command produced {result_tokens} tokens of output. Pipe through head or filter.",
        )

    return False, "", 0, ""


_ANALYZERS = {
    "Read": _analyze_read,
    "read": _analyze_read,
    "Grep": _analyze_grep,
    "grep": _analyze_grep,
    "Bash": _analyze_bash,
    "bash": _analyze_bash,
}


def analyze_tool_usage(messages: List[dict]) -> ToolAnalysis:
    """Analyze tool calls in a conversation for waste."""
    calls: List[ToolCall] = []
    total_tokens = 0
    total_waste = 0

    # Pair tool_use with tool_result
    pending_tool = None

    for i, msg in enumerate(messages):
        content = msg.get("content", "")

        # Look for tool_use in assistant messages
        if msg.get("role") == "assistant" and isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "tool_use":
                    pending_tool = {
                        "index": i,
                        "name": item.get("name", "unknown"),
                        "input": item.get("input", {}),
                    }

        # Look for tool_result
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "tool_result":
                    result_content = item.get("content", "")
                    if isinstance(result_content, list):
                        result_text = ""
                        for sub in result_content:
                            if isinstance(sub, dict) and sub.get("type") == "text":
                                result_text += sub.get("text", "")
                    else:
                        result_text = str(result_content)

                    tokens = count_tokens(result_text)
                    total_tokens += tokens

                    tool_name = pending_tool["name"] if pending_tool else "unknown"
                    tool_input = pending_tool["input"] if pending_tool else {}
                    tool_index = pending_tool["index"] if pending_tool else i

                    # Analyze for waste
                    analyzer = _ANALYZERS.get(tool_name)
                    if analyzer:
                        is_waste, waste_type, savings, suggestion = analyzer(
                            tool_input, result_text, tokens
                        )
                    else:
                        is_waste = tokens > 2000
                        waste_type = "large_result" if is_waste else ""
                        savings = tokens - 500 if is_waste else 0
                        suggestion = f"Large tool result ({tokens} tokens)" if is_waste else ""

                    if is_waste:
                        total_waste += savings

                    calls.append(ToolCall(
                        index=tool_index,
                        tool_name=tool_name,
                        input_summary=str(tool_input)[:100],
                        result_tokens=tokens,
                        is_wasteful=is_waste,
                        waste_type=waste_type,
                        savings_possible=savings,
                        suggestion=suggestion,
                    ))
                    pending_tool = None

        elif isinstance(content, str) and pending_tool:
            # Simple text result
            tokens = count_tokens(content)
            total_tokens += tokens
            pending_tool = None

    # Identify recurring patterns
    patterns = []
    waste_types = [c.waste_type for c in calls if c.is_wasteful]
    if waste_types.count("full_file_read") >= 2:
        patterns.append("Repeated full file reads — use offset/limit consistently")
    if waste_types.count("grep_content_dump") >= 2:
        patterns.append("Grep content dumps — always search files_with_matches first")
    if any(wt.startswith("bash_") for wt in waste_types):
        patterns.append("Using Bash for tasks that have dedicated tools (Read, Grep, Glob)")

    wasteful_count = sum(1 for c in calls if c.is_wasteful)

    # Waste is amplified: each wasteful token stays in context for all remaining messages
    avg_remaining = len(calls) // 2  # average number of messages it persists
    per_session_waste = total_waste * avg_remaining

    return ToolAnalysis(
        total_tool_calls=len(calls),
        total_tool_tokens=total_tokens,
        wasteful_calls=wasteful_count,
        total_waste=total_waste,
        calls=calls,
        patterns=patterns,
        per_session_waste=per_session_waste,
    )


def format_tool_report(analysis: ToolAnalysis) -> str:
    """Format tool analysis report."""
    a = analysis
    lines = [
        "=" * 70,
        "  TOOL USAGE ANALYSIS",
        "=" * 70,
        "",
        f"  Tool calls:          {a.total_tool_calls}",
        f"  Total tool tokens:   {a.total_tool_tokens:,}",
        f"  Wasteful calls:      {a.wasteful_calls}",
        f"  Direct token waste:  {a.total_waste:,}",
        f"  Amplified waste:     {a.per_session_waste:,} (persists in context)",
        "",
    ]

    if a.patterns:
        lines.extend([
            "-" * 70,
            "  RECURRING PATTERNS",
            "-" * 70,
            "",
        ])
        for p in a.patterns:
            lines.append(f"  ! {p}")
        lines.append("")

    wasteful = [c for c in a.calls if c.is_wasteful]
    if wasteful:
        lines.extend([
            "-" * 70,
            f"  WASTEFUL CALLS (top {min(len(wasteful), 10)})",
            "-" * 70,
            "",
        ])
        for c in wasteful[:10]:
            lines.append(f"  [{c.tool_name}] msg #{c.index} — {c.result_tokens:,} tokens")
            lines.append(f"    {c.suggestion}")
            lines.append(f"    Could save: ~{c.savings_possible:,} tokens")
            lines.append("")

    lines.append("=" * 70)
    return '\n'.join(lines)
