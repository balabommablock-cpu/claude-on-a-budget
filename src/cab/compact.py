"""Conversation history analyzer — the #1 token cost nobody optimizes.

CLAUDE.md is ~2,500 tokens/msg (fixed). But conversation history grows
QUADRATICALLY — every message re-sends everything before it. By message 25
you're sending 21,000+ tokens of history on EVERY call. That's where
the real money goes.

This module parses real Claude Code session logs and shows:
- Where context ballooned
- Which messages were the most expensive
- Where the optimal /clear point was
- What could have been pruned
- Actual dollar spend breakdown per message
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .tokenizer import count_tokens, estimate_cost


@dataclass
class Turn:
    """One conversational turn (user msg + assistant response + tool results)."""
    index: int
    role: str
    text: str
    tokens: int
    cumulative_context: int   # total tokens sent on this API call
    is_tool_result: bool = False
    tool_name: str = ""
    could_be_smaller: bool = False
    waste_reason: str = ""
    savings_possible: int = 0


@dataclass
class ClearPoint:
    """A recommended /clear point."""
    after_message: int
    reason: str
    tokens_at_point: int
    would_save: int


@dataclass
class ConversationAnalysis:
    """Full analysis of a conversation's token economics."""
    total_api_calls: int
    total_input_tokens_sent: int       # sum of ALL tokens sent across ALL calls
    system_prompt_tokens: int
    system_prompt_pct: float
    history_tokens_sent: int           # cumulative history across all calls
    history_pct: float
    tool_result_tokens_sent: int
    tool_result_pct: float
    peak_context_tokens: int
    peak_context_message: int
    turns: List[Turn]
    clear_points: List[ClearPoint]
    wasteful_turns: List[Turn]
    optimal_clear: Optional[ClearPoint]


def _extract_text(content) -> Tuple[str, bool, str]:
    """Extract text from message content. Returns (text, is_tool_result, tool_name)."""
    if isinstance(content, str):
        return content, False, ""
    if isinstance(content, list):
        parts = []
        is_tool = False
        tool_name = ""
        for item in content:
            if isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(item.get("text", ""))
                elif item.get("type") == "tool_result":
                    is_tool = True
                    c = item.get("content", "")
                    if isinstance(c, list):
                        for sub in c:
                            if isinstance(sub, dict) and sub.get("type") == "text":
                                parts.append(sub.get("text", ""))
                    else:
                        parts.append(str(c))
                elif item.get("type") == "tool_use":
                    is_tool = True
                    tool_name = item.get("name", "")
                    parts.append(json.dumps(item.get("input", {})))
            elif isinstance(item, str):
                parts.append(item)
        return '\n'.join(parts), is_tool, tool_name
    return str(content), False, ""


def _detect_waste(text: str, is_tool: bool, tool_name: str) -> Tuple[bool, str, int]:
    """Detect if a turn was wasteful and estimate savings."""
    tokens = count_tokens(text)

    # Full file reads when offset/limit would suffice
    if is_tool and tokens > 500:
        lines = text.count('\n')
        if lines > 200:
            savings = tokens - 200  # could have read 200 lines
            return True, f"Full file read ({lines} lines, {tokens} tokens) — use offset/limit", savings

    # Grep content mode dumping too many results
    if is_tool and tool_name in ("Grep", "grep", "rg"):
        if tokens > 800:
            return True, f"Grep dumped {tokens} tokens — use files_with_matches first", tokens - 200

    # Duplicate or near-duplicate messages (re-reading same file)
    if tokens > 1000 and is_tool:
        return True, f"Large tool result ({tokens} tokens) staying in context", tokens // 2

    return False, "", 0


def analyze_conversation(messages: List[dict],
                         system_prompt_tokens: int = 2500,
                         price_per_million: float = 3.0) -> ConversationAnalysis:
    """Analyze a conversation's token economics.

    Args:
        messages: List of message dicts with 'role' and 'content'
        system_prompt_tokens: Estimated system prompt size (CLAUDE.md + harness)
        price_per_million: API pricing
    """
    turns: List[Turn] = []
    running_history = 0
    total_input_sent = 0
    total_history_sent = 0
    total_tool_sent = 0
    peak_context = 0
    peak_msg = 0
    wasteful: List[Turn] = []

    for i, msg in enumerate(messages):
        role = msg.get("role", "unknown")
        if role == "system":
            continue

        text, is_tool, tool_name = _extract_text(msg.get("content", ""))
        tokens = count_tokens(text) if text else 0

        # On each API call (user message), the context is:
        # system_prompt + all previous messages + current message
        running_history += tokens
        context_at_call = system_prompt_tokens + running_history

        if role == "user":
            total_input_sent += context_at_call

        if context_at_call > peak_context:
            peak_context = context_at_call
            peak_msg = i

        # Detect waste
        is_waste, reason, savings = _detect_waste(text, is_tool, tool_name)

        turn = Turn(
            index=i,
            role=role,
            text=text[:200] + "..." if len(text) > 200 else text,
            tokens=tokens,
            cumulative_context=context_at_call,
            is_tool_result=is_tool,
            tool_name=tool_name,
            could_be_smaller=is_waste,
            waste_reason=reason,
            savings_possible=savings,
        )
        turns.append(turn)

        if is_tool:
            total_tool_sent += tokens
        total_history_sent += tokens

        if is_waste:
            wasteful.append(turn)

    # Find optimal /clear points
    clear_points: List[ClearPoint] = []

    # Strategy: find messages where history exceeds 2x system prompt
    for t in turns:
        if t.role == "user" and t.cumulative_context > system_prompt_tokens * 3:
            would_save = t.cumulative_context - system_prompt_tokens - 500
            clear_points.append(ClearPoint(
                after_message=t.index,
                reason=f"Context hit {t.cumulative_context:,} tokens ({t.cumulative_context/system_prompt_tokens:.1f}x system prompt)",
                tokens_at_point=t.cumulative_context,
                would_save=would_save,
            ))
            break  # first one is the most impactful

    # Also flag the midpoint as a natural clear point
    if len(turns) > 10:
        mid = len(turns) // 2
        mid_turn = turns[mid]
        would_save_mid = mid_turn.cumulative_context - system_prompt_tokens
        clear_points.append(ClearPoint(
            after_message=mid_turn.index,
            reason=f"Session midpoint — context at {mid_turn.cumulative_context:,} tokens",
            tokens_at_point=mid_turn.cumulative_context,
            would_save=would_save_mid,
        ))

    # Optimal clear = the one that saves the most
    optimal = max(clear_points, key=lambda c: c.would_save) if clear_points else None

    # Percentages
    total = total_input_sent or 1
    sys_pct = (system_prompt_tokens * len([t for t in turns if t.role == "user"])) / total * 100
    hist_pct = total_history_sent / total * 100
    tool_pct = total_tool_sent / total * 100

    return ConversationAnalysis(
        total_api_calls=len([t for t in turns if t.role == "user"]),
        total_input_tokens_sent=total_input_sent,
        system_prompt_tokens=system_prompt_tokens,
        system_prompt_pct=sys_pct,
        history_tokens_sent=total_history_sent,
        history_pct=hist_pct,
        tool_result_tokens_sent=total_tool_sent,
        tool_result_pct=tool_pct,
        peak_context_tokens=peak_context,
        peak_context_message=peak_msg,
        turns=turns,
        clear_points=clear_points,
        wasteful_turns=wasteful,
        optimal_clear=optimal,
    )


def analyze_log_file(log_path: Path,
                     system_prompt_tokens: int = 2500) -> ConversationAnalysis:
    """Analyze a Claude Code JSONL log file."""
    messages = []
    with open(log_path, 'r', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if isinstance(msg, dict) and "role" in msg:
                    messages.append(msg)
            except json.JSONDecodeError:
                continue
    return analyze_conversation(messages, system_prompt_tokens)


def format_compact_report(analysis: ConversationAnalysis,
                          price_per_million: float = 3.0) -> str:
    """Format the conversation analysis as a report."""
    a = analysis
    total_cost = estimate_cost(a.total_input_tokens_sent, price_per_million)

    lines = [
        "=" * 70,
        "  CONVERSATION TOKEN ANALYSIS",
        "  (Where your money actually goes)",
        "=" * 70,
        "",
        f"  API calls made:        {a.total_api_calls}",
        f"  Total input tokens:    {a.total_input_tokens_sent:,}",
        f"  Total cost:            ${total_cost:.4f}",
        f"  Peak context size:     {a.peak_context_tokens:,} tokens (message #{a.peak_context_message})",
        "",
        "-" * 70,
        "  TOKEN SPEND BREAKDOWN",
        "-" * 70,
        "",
    ]

    # Visual bar chart
    sys_tokens = a.system_prompt_tokens * a.total_api_calls
    hist_tokens = a.history_tokens_sent
    tool_tokens = a.tool_result_tokens_sent

    max_bar = 40
    total = sys_tokens + hist_tokens + tool_tokens or 1

    sys_bar = int(sys_tokens / total * max_bar)
    hist_bar = int(hist_tokens / total * max_bar)
    tool_bar = int(tool_tokens / total * max_bar)

    lines.extend([
        f"  System prompt   {'#' * sys_bar:<{max_bar}} {a.system_prompt_pct:.0f}%",
        f"  Conv. history   {'@' * hist_bar:<{max_bar}} {a.history_pct:.0f}%",
        f"  Tool results    {'*' * tool_bar:<{max_bar}} {a.tool_result_pct:.0f}%",
        "",
        "  # = system prompt (CLAUDE.md + harness) — cab compress helps here",
        "  @ = conversation history — /clear helps here",
        "  * = tool results (file reads, grep) — smarter reads help here",
        "",
    ])

    # Context growth curve
    lines.extend([
        "-" * 70,
        "  CONTEXT GROWTH (tokens sent per API call)",
        "-" * 70,
        "",
    ])

    user_turns = [t for t in a.turns if t.role == "user"]
    if user_turns:
        max_ctx = max(t.cumulative_context for t in user_turns)
        step = max(1, len(user_turns) // 15)
        for i in range(0, len(user_turns), step):
            t = user_turns[i]
            bar_len = int(t.cumulative_context / max(max_ctx, 1) * 35)
            bar = '=' * bar_len
            cost = estimate_cost(t.cumulative_context, price_per_million)
            lines.append(f"  msg {t.index:>3} |{bar:<35} {t.cumulative_context:>7,} (${cost:.4f})")
        lines.append("")

    # Wasteful turns
    if a.wasteful_turns:
        lines.extend([
            "-" * 70,
            f"  WASTEFUL TURNS ({len(a.wasteful_turns)} found)",
            "-" * 70,
            "",
        ])
        for t in a.wasteful_turns[:10]:
            lines.append(f"  msg #{t.index}: {t.waste_reason}")
            lines.append(f"         Could save ~{t.savings_possible:,} tokens")
            lines.append("")

    # Clear point recommendations
    if a.clear_points:
        lines.extend([
            "-" * 70,
            "  RECOMMENDED /clear POINTS",
            "-" * 70,
            "",
        ])
        for cp in a.clear_points:
            saved_cost = estimate_cost(cp.would_save * 5, price_per_million)  # remaining msgs
            lines.append(f"  After message #{cp.after_message}:")
            lines.append(f"    {cp.reason}")
            lines.append(f"    Would save ~{cp.would_save:,} tokens on subsequent messages")
            lines.append(f"    Estimated savings: ${saved_cost:.4f} for rest of session")
            lines.append("")

    if a.optimal_clear:
        lines.extend([
            "-" * 70,
            "  OPTIMAL /clear POINT",
            "-" * 70,
            "",
            f"  /clear after message #{a.optimal_clear.after_message}",
            f"  Saves ~{a.optimal_clear.would_save:,} tokens on every subsequent message",
            "",
        ])

    lines.append("=" * 70)
    return '\n'.join(lines)


def simulate_session(num_messages: int = 25,
                     system_prompt_tokens: int = 2500,
                     avg_user_tokens: int = 150,
                     avg_assistant_tokens: int = 400,
                     avg_tool_tokens: int = 300,
                     large_read_count: int = 3,
                     large_read_tokens: int = 1500) -> ConversationAnalysis:
    """Simulate a realistic Claude Code session for demonstration.

    Models a conversation with growing history, tool results, and
    occasional large file reads — matching real-world usage patterns.
    """
    messages = []

    for i in range(num_messages):
        # User message
        text = "x " * (avg_user_tokens // 2)
        messages.append({"role": "user", "content": text})

        # Simulate a large file read on some turns
        if i < large_read_count:
            tool_text = "line of code\n" * (large_read_tokens // 3)
            messages.append({
                "role": "assistant",
                "content": [{"type": "tool_use", "name": "Read", "input": {"file": "large.ts"}}],
            })
            messages.append({
                "role": "user",
                "content": [{"type": "tool_result", "content": tool_text}],
            })
        else:
            # Normal tool result
            tool_text = "y " * (avg_tool_tokens // 2)
            messages.append({
                "role": "assistant",
                "content": [{"type": "tool_use", "name": "Edit", "input": {}}],
            })
            messages.append({
                "role": "user",
                "content": [{"type": "tool_result", "content": tool_text}],
            })

        # Assistant response
        assistant_text = "z " * (avg_assistant_tokens // 2)
        messages.append({"role": "assistant", "content": assistant_text})

    return analyze_conversation(messages, system_prompt_tokens)
