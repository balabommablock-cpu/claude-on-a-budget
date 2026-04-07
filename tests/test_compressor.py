"""Tests for the compression engine."""

import os
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from cab.tokenizer import count_tokens
from cab.parser import parse, unparse, SemanticTag, NodeType
from cab.compressor import compress, is_already_compressed, _strip_filler
from cab.profiles import CONSERVATIVE, MODERATE, AGGRESSIVE


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_claude.md"
SAMPLE = FIXTURE_PATH.read_text()


# --- Tokenizer tests ---

def test_token_count_nonzero():
    assert count_tokens("Hello world") > 0


def test_token_count_scales():
    short = count_tokens("hello")
    long = count_tokens("hello " * 100)
    assert long > short * 10


# --- Parser tests ---

def test_parse_produces_nodes():
    nodes = parse(SAMPLE)
    assert len(nodes) > 0


def test_parse_finds_headings():
    nodes = parse(SAMPLE)
    headings = [n for n in nodes if n.type == NodeType.HEADING]
    assert len(headings) > 5


def test_parse_finds_code_blocks():
    nodes = parse(SAMPLE)
    code_blocks = [n for n in nodes if n.type == NodeType.CODE_BLOCK]
    assert len(code_blocks) > 3


def test_parse_finds_tables():
    nodes = parse(SAMPLE)
    tables = [n for n in nodes if n.type == NodeType.TABLE]
    assert len(tables) >= 2


def test_parse_tags_constraints():
    nodes = parse(SAMPLE)
    constraints = [n for n in nodes if n.tag == SemanticTag.CONSTRAINT]
    assert len(constraints) > 0, "Should find MUST/NEVER/ALWAYS rules"


def test_parse_finds_decoration():
    nodes = parse(SAMPLE)
    decoration = [n for n in nodes if n.tag == SemanticTag.DECORATION]
    assert len(decoration) > 0, "Should find HRs and blank lines"


def test_roundtrip_preserves_content():
    """Parse + unparse should produce identical content."""
    nodes = parse(SAMPLE)
    roundtripped = unparse(nodes)
    # Should be identical or differ only by trailing whitespace
    assert roundtripped.strip() == SAMPLE.strip()


# --- Filler removal tests ---

def test_filler_removal_basic():
    text = "Please note that all code should follow patterns."
    result = _strip_filler(text)
    assert "Please note that" not in result
    assert "code should follow" in result


def test_filler_removal_preserves_meaning():
    text = "You MUST use parameterized queries."
    result = _strip_filler(text)
    assert "MUST" in result
    assert "parameterized" in result


def test_filler_no_semantic_mutation():
    """Critical: 'should be' must NOT become 'must be'."""
    text = "Code should be clean and readable."
    result = _strip_filler(text)
    assert "should" in result.lower(), "'should' must not be changed to 'must'"


def test_filler_preserves_negations():
    text = "You should NEVER skip tests."
    result = _strip_filler(text)
    assert "NEVER" in result


# --- Compressor tests ---

def test_compress_reduces_tokens():
    compressed, meta = compress(SAMPLE, profile="moderate", force=True)
    orig_tokens = count_tokens(SAMPLE)
    comp_tokens = count_tokens(compressed)
    assert comp_tokens < orig_tokens, "Compression should reduce tokens"


def test_compress_conservative_smallest_reduction():
    comp_c, _ = compress(SAMPLE, profile="conservative", force=True)
    comp_m, _ = compress(SAMPLE, profile="moderate", force=True)
    comp_a, _ = compress(SAMPLE, profile="aggressive", force=True)
    tok_c = count_tokens(comp_c)
    tok_m = count_tokens(comp_m)
    tok_a = count_tokens(comp_a)
    assert tok_c >= tok_m >= tok_a, "aggressive < moderate < conservative"


def test_compress_preserves_constraints():
    compressed, _ = compress(SAMPLE, profile="aggressive", force=True)
    # Key constraints must survive even aggressive compression
    assert "MUST" in compressed
    assert "NEVER" in compressed
    assert "ALWAYS" in compressed
    assert "DO NOT" in compressed
    assert "CRITICAL" in compressed


def test_compress_removes_decoration():
    compressed, meta = compress(SAMPLE, profile="moderate", force=True)
    # HRs should be gone
    lines = compressed.split('\n')
    hr_lines = [l for l in lines if l.strip() in ('---', '***', '===')]
    assert len(hr_lines) == 0, "Horizontal rules should be removed"


def test_compress_idempotent():
    """Compressing twice should produce the same result."""
    first, _ = compress(SAMPLE, profile="moderate", force=True)
    # Second pass should detect marker and skip
    second, meta = compress(first, profile="moderate")
    assert meta.get("skipped") is True


def test_compress_force_recompresses():
    first, _ = compress(SAMPLE, profile="moderate", force=True)
    second, meta = compress(first, profile="moderate", force=True)
    assert meta.get("skipped") is not True


def test_compress_adds_marker():
    compressed, _ = compress(SAMPLE, profile="moderate", force=True)
    assert "cab-compressed" in compressed


def test_no_semantic_mutation_should_to_must():
    """The critical test: 'should' must never become 'must'."""
    text = """# Rules
- Code should be well-documented
- You should write tests
- Tests should cover edge cases
"""
    compressed, _ = compress(text, profile="aggressive", force=True)
    # Count 'should' occurrences — must be preserved
    assert compressed.lower().count("should") >= 2


def test_keep_directive():
    text = """# Rules
<!-- keep -->
This paragraph must be kept exactly as-is, word for word.

This paragraph can be compressed normally.
"""
    compressed, _ = compress(text, profile="aggressive", force=True)
    assert "exactly as-is" in compressed


def test_significant_compression():
    """The whole point: we should save meaningful tokens."""
    compressed, _ = compress(SAMPLE, profile="moderate", force=True)
    orig_tokens = count_tokens(SAMPLE)
    comp_tokens = count_tokens(compressed)
    reduction = (orig_tokens - comp_tokens) / orig_tokens * 100
    assert reduction > 15, f"Expected >15% reduction, got {reduction:.1f}%"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
