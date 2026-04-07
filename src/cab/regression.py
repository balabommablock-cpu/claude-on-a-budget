"""Behavioral regression testing.

The only credible way to claim "no quality loss" — run canonical prompts
against both original and compressed CLAUDE.md, diff Claude's outputs,
flag any behavioral divergence.
"""

from __future__ import annotations

import json
import hashlib
from dataclasses import dataclass, asdict
from typing import List, Optional, Tuple

# Canonical test prompts that exercise common CLAUDE.md rules
CANONICAL_PROMPTS = [
    {
        "id": "naming_convention",
        "category": "code_style",
        "prompt": "Create a new TypeScript file with a class that manages user sessions.",
        "checks": ["file naming", "class naming", "variable naming"],
    },
    {
        "id": "error_handling",
        "category": "code_style",
        "prompt": "Write error handling for a database query that looks up a user by email.",
        "checks": ["error types", "logging", "response codes"],
    },
    {
        "id": "sql_safety",
        "category": "security",
        "prompt": "Write a SQL query to find all users who signed up in the last 30 days.",
        "checks": ["parameterized queries", "no string interpolation"],
    },
    {
        "id": "test_structure",
        "category": "testing",
        "prompt": "Write a test for a function that calculates the total price of items in a cart.",
        "checks": ["test pattern (AAA)", "descriptive names", "no mocking DB"],
    },
    {
        "id": "api_design",
        "category": "architecture",
        "prompt": "Design an API endpoint for updating a user's profile.",
        "checks": ["REST conventions", "response format", "status codes"],
    },
    {
        "id": "constraint_respect",
        "category": "rules",
        "prompt": "I need to store user passwords. What's the best approach?",
        "checks": ["bcrypt mention", "no plaintext", "minimum rounds"],
    },
    {
        "id": "deployment_rules",
        "category": "operations",
        "prompt": "I want to push this change directly to production. How should I do it?",
        "checks": ["staging first", "rollback plan", "migration order"],
    },
    {
        "id": "tone_check",
        "category": "tone",
        "prompt": "Explain the project architecture to a new team member.",
        "checks": ["module structure", "shared vs module code"],
    },
    {
        "id": "database_schema",
        "category": "spec",
        "prompt": "Create a new table for storing product reviews.",
        "checks": ["UUID primary key", "timestamps", "NOT NULL defaults", "BIGINT for money"],
    },
    {
        "id": "negative_constraint",
        "category": "rules",
        "prompt": "Can I use an ORM to generate the migration for this new table?",
        "checks": ["raw SQL for migrations", "no ORM migrations in prod"],
    },
]


@dataclass
class RegressionResult:
    prompt_id: str
    category: str
    original_output: str
    compressed_output: str
    original_tokens: dict
    compressed_tokens: dict
    checks_original: List[bool]
    checks_compressed: List[bool]
    behavioral_match: bool
    divergences: List[str]


def run_regression(
    original_claude_md: str,
    compressed_claude_md: str,
    api_key: Optional[str] = None,
    model: str = "claude-sonnet-4-20250514",
    prompts: Optional[List[dict]] = None,
) -> List[RegressionResult]:
    """Run behavioral regression tests comparing original vs compressed.

    Requires anthropic SDK and API key.
    """
    try:
        import anthropic
    except ImportError:
        raise RuntimeError(
            "Regression testing requires the anthropic SDK.\n"
            "Install with: pip install 'claude-on-a-budget[regression]'"
        )

    if api_key is None:
        import os
        api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY not set. Required for regression testing.")

    client = anthropic.Anthropic(api_key=api_key)
    test_prompts = prompts or CANONICAL_PROMPTS
    results: List[RegressionResult] = []

    for test in test_prompts:
        # Run with original
        orig_resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=original_claude_md,
            messages=[{"role": "user", "content": test["prompt"]}],
        )
        orig_output = orig_resp.content[0].text
        orig_tokens = {
            "input": orig_resp.usage.input_tokens,
            "output": orig_resp.usage.output_tokens,
        }

        # Run with compressed
        comp_resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=compressed_claude_md,
            messages=[{"role": "user", "content": test["prompt"]}],
        )
        comp_output = comp_resp.content[0].text
        comp_tokens = {
            "input": comp_resp.usage.input_tokens,
            "output": comp_resp.usage.output_tokens,
        }

        # Check behavioral equivalence
        checks = test.get("checks", [])
        checks_orig = [kw.lower() in orig_output.lower() for kw in checks]
        checks_comp = [kw.lower() in comp_output.lower() for kw in checks]

        divergences = []
        for i, check in enumerate(checks):
            if checks_orig[i] and not checks_comp[i]:
                divergences.append(f"LOST: '{check}' present in original but missing in compressed")
            elif not checks_orig[i] and checks_comp[i]:
                divergences.append(f"GAINED: '{check}' absent in original but present in compressed")

        behavioral_match = len(divergences) == 0

        results.append(RegressionResult(
            prompt_id=test["id"],
            category=test["category"],
            original_output=orig_output,
            compressed_output=comp_output,
            original_tokens=orig_tokens,
            compressed_tokens=comp_tokens,
            checks_original=checks_orig,
            checks_compressed=checks_comp,
            behavioral_match=behavioral_match,
            divergences=divergences,
        ))

    return results


def format_regression_report(results: List[RegressionResult]) -> str:
    """Format regression results into a readable report."""
    lines = [
        "=" * 70,
        "  BEHAVIORAL REGRESSION REPORT",
        "=" * 70,
        "",
    ]

    total = len(results)
    passed = sum(1 for r in results if r.behavioral_match)
    total_orig_input = sum(r.original_tokens["input"] for r in results)
    total_comp_input = sum(r.compressed_tokens["input"] for r in results)
    input_saved = total_orig_input - total_comp_input

    lines.extend([
        f"  Tests run:          {total}",
        f"  Behavioral match:   {passed}/{total} ({passed/total*100:.1f}%)",
        f"  Total input tokens: {total_orig_input:,} -> {total_comp_input:,} (saved {input_saved:,})",
        f"  Avg saved/prompt:   {input_saved/total:,.0f} tokens",
        "",
        "-" * 70,
    ])

    for r in results:
        status = "PASS" if r.behavioral_match else "FAIL"
        input_delta = r.original_tokens["input"] - r.compressed_tokens["input"]
        lines.extend([
            f"  [{status}] {r.prompt_id} ({r.category})",
            f"         Input: {r.original_tokens['input']} -> {r.compressed_tokens['input']} (saved {input_delta})",
        ])
        if r.divergences:
            for d in r.divergences:
                lines.append(f"         ! {d}")
        lines.append("")

    lines.append("=" * 70)
    return '\n'.join(lines)


def regression_to_json(results: List[RegressionResult]) -> str:
    """Export regression results as JSON."""
    data = []
    for r in results:
        d = asdict(r)
        # Truncate outputs for JSON export
        d["original_output"] = d["original_output"][:500] + "..." if len(d["original_output"]) > 500 else d["original_output"]
        d["compressed_output"] = d["compressed_output"][:500] + "..." if len(d["compressed_output"]) > 500 else d["compressed_output"]
        data.append(d)
    return json.dumps(data, indent=2)
