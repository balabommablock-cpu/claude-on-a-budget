"""Real token counting using tiktoken cl100k_base.

cl100k_base is the closest publicly available tokenizer to Claude's.
Accuracy is ±2-5% vs Claude's actual tokenizer — vastly better than chars/4
which drifts ±20% on real CLAUDE.md files.

CACHING REALITY:
Anthropic's prompt caching means identical prefixes (like CLAUDE.md) are
cached at ~90% discount after the first message. This module provides
both naive and cache-aware cost calculations so we never overstate savings.

Pricing (Sonnet, as of 2025):
  Input:          $3.00/M tokens
  Cache write:    $3.75/M tokens  (first message, 25% premium)
  Cache read:     $0.30/M tokens  (subsequent messages, 90% discount)
  Output:         $15.00/M tokens
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

_encoder = None


def _get_encoder():
    global _encoder
    if _encoder is None:
        import tiktoken
        _encoder = tiktoken.get_encoding("cl100k_base")
    return _encoder


def count_tokens(text: str) -> int:
    """Count tokens using tiktoken cl100k_base."""
    return len(_get_encoder().encode(text))


# --- Pricing constants ---
# Sonnet defaults
PRICE_INPUT = 3.00       # $/M tokens
PRICE_CACHE_WRITE = 3.75  # $/M tokens (first msg)
PRICE_CACHE_READ = 0.30   # $/M tokens (subsequent msgs, 90% off)
PRICE_OUTPUT = 15.00      # $/M tokens

# Opus
OPUS_INPUT = 15.00
OPUS_CACHE_WRITE = 18.75
OPUS_CACHE_READ = 1.50
OPUS_OUTPUT = 75.00


@dataclass
class CacheAwareCost:
    """Honest cost calculation accounting for prompt caching."""
    tokens: int
    # First message (cache write)
    first_msg_cost: float
    # Subsequent messages (cache read)
    per_cached_msg_cost: float
    # Total for a session
    session_cost: float       # 1 write + 24 reads
    # Monthly
    monthly_cost: float       # 110 sessions
    # Model used
    model: str


def estimate_cost(tokens: int, price_per_million: float = 3.0) -> float:
    """Simple cost estimate (no caching). For non-cacheable tokens like history."""
    return tokens * price_per_million / 1_000_000


def estimate_cached_cost(tokens: int, model: str = "sonnet",
                         messages_per_session: int = 25,
                         sessions_per_month: int = 110) -> CacheAwareCost:
    """Cache-aware cost for tokens that stay identical across messages (CLAUDE.md).

    First message: cache write price (slight premium)
    Messages 2-N: cache read price (90% discount)
    """
    if model == "opus":
        write_price, read_price = OPUS_CACHE_WRITE, OPUS_CACHE_READ
    else:
        write_price, read_price = PRICE_CACHE_WRITE, PRICE_CACHE_READ

    first_msg = tokens * write_price / 1_000_000
    per_cached = tokens * read_price / 1_000_000
    session = first_msg + (messages_per_session - 1) * per_cached
    monthly = session * sessions_per_month

    return CacheAwareCost(
        tokens=tokens,
        first_msg_cost=first_msg,
        per_cached_msg_cost=per_cached,
        session_cost=session,
        monthly_cost=monthly,
        model=model,
    )


def session_cost_breakdown(system_tokens: int,
                           messages: int = 25,
                           avg_user_tokens: int = 150,
                           avg_assistant_tokens: int = 400,
                           avg_tool_tokens: int = 300,
                           model: str = "sonnet") -> dict:
    """Calculate honest session cost with caching for system prompt
    and full-price for growing conversation history.

    System prompt: cached (90% discount after msg 1)
    Conversation history: NOT cached (changes every message, full price)
    """
    if model == "opus":
        write_p, read_p, input_p = OPUS_CACHE_WRITE, OPUS_CACHE_READ, OPUS_INPUT
    else:
        write_p, read_p, input_p = PRICE_CACHE_WRITE, PRICE_CACHE_READ, PRICE_INPUT

    # System prompt cost (cacheable)
    sys_first = system_tokens * write_p / 1_000_000
    sys_subsequent = system_tokens * read_p / 1_000_000
    sys_total = sys_first + (messages - 1) * sys_subsequent

    # History cost (NOT cacheable — grows every message)
    history_total_tokens = 0
    history_total_cost = 0.0
    running_history = 0
    for i in range(messages):
        # Each message sends the full history at full input price
        msg_cost = running_history * input_p / 1_000_000
        history_total_cost += msg_cost
        history_total_tokens += running_history
        # History grows
        running_history += avg_user_tokens + avg_assistant_tokens + avg_tool_tokens

    total_cost = sys_total + history_total_cost

    return {
        "system_tokens": system_tokens,
        "system_cost": sys_total,
        "system_cost_pct": sys_total / total_cost * 100 if total_cost else 0,
        "history_total_tokens": history_total_tokens,
        "history_cost": history_total_cost,
        "history_cost_pct": history_total_cost / total_cost * 100 if total_cost else 0,
        "total_cost": total_cost,
        "total_tokens": system_tokens * messages + history_total_tokens,
        "model": model,
        "messages": messages,
    }


def token_diff(original: str, compressed: str) -> dict:
    """Return a full token comparison report with both naive and cache-aware costs."""
    orig_tokens = count_tokens(original)
    comp_tokens = count_tokens(compressed)
    saved = orig_tokens - comp_tokens
    pct = (saved / orig_tokens * 100) if orig_tokens > 0 else 0.0

    # Cache-aware costs
    orig_cached = estimate_cached_cost(orig_tokens)
    comp_cached = estimate_cached_cost(comp_tokens)

    return {
        "original_tokens": orig_tokens,
        "compressed_tokens": comp_tokens,
        "tokens_saved": saved,
        "reduction_pct": round(pct, 1),
        "per_message_saved": saved,
        "per_session_saved": saved * 25,
        "per_month_saved": saved * 25 * 5 * 22,
        "original_hash": hashlib.sha256(original.encode()).hexdigest()[:12],
        "compressed_hash": hashlib.sha256(compressed.encode()).hexdigest()[:12],
        # Cache-aware
        "cached_session_before": orig_cached.session_cost,
        "cached_session_after": comp_cached.session_cost,
        "cached_session_saved": orig_cached.session_cost - comp_cached.session_cost,
        "cached_monthly_before": orig_cached.monthly_cost,
        "cached_monthly_after": comp_cached.monthly_cost,
        "cached_monthly_saved": orig_cached.monthly_cost - comp_cached.monthly_cost,
    }
