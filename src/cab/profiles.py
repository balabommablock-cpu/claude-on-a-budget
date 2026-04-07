"""Pluggable compression profiles.

Different CLAUDE.md styles need different treatment. A design-system file
should compress differently than a code-standards file.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .parser import SemanticTag


@dataclass(frozen=True)
class CompressionProfile:
    name: str
    description: str
    # What to do with each semantic tag
    remove_decoration: bool = True
    compress_prose: bool = True
    remove_examples: bool = False        # aggressive only
    keep_first_example: bool = True      # moderate: keep 1 per section
    collapse_tables: bool = False        # aggressive only
    strip_filler: bool = True
    collapse_blank_lines: bool = True
    remove_html_comments: bool = True
    # Limits
    max_examples_per_section: int = 1    # -1 for unlimited


CONSERVATIVE = CompressionProfile(
    name="conservative",
    description="Minimal compression — remove decoration and whitespace only",
    compress_prose=False,
    strip_filler=False,
    keep_first_example=True,
    max_examples_per_section=-1,  # keep all
)

MODERATE = CompressionProfile(
    name="moderate",
    description="Balanced — remove decoration, condense prose, keep 1 example per section",
    compress_prose=True,
    strip_filler=True,
    keep_first_example=True,
    max_examples_per_section=1,
)

AGGRESSIVE = CompressionProfile(
    name="aggressive",
    description="Maximum compression — strip examples, collapse tables, condense everything",
    compress_prose=True,
    strip_filler=True,
    remove_examples=True,
    collapse_tables=True,
    keep_first_example=False,
    max_examples_per_section=0,
)

PROFILES = {
    "conservative": CONSERVATIVE,
    "moderate": MODERATE,
    "aggressive": AGGRESSIVE,
}


def get_profile(name: str) -> CompressionProfile:
    if name not in PROFILES:
        raise ValueError(f"Unknown profile: {name}. Available: {list(PROFILES.keys())}")
    return PROFILES[name]


def auto_detect(text: str) -> str:
    """Auto-detect the best profile based on CLAUDE.md content."""
    lower = text.lower()
    code_block_count = text.count('```')
    table_count = text.count('|---|')

    # Design-system files: lots of CSS vars, color values, spacing
    if any(kw in lower for kw in ('--color-', '--spacing-', 'design token', 'figma')):
        return "aggressive"  # examples are often redundant in design systems

    # Heavy example files: many code blocks
    if code_block_count > 8:
        return "moderate"  # trim examples but keep one per section

    # Small, tight files: already lean
    if len(text) < 1500:
        return "conservative"

    return "moderate"
