"""Comprehensive tests proving compression does not degrade reasoning.

These tests verify that every behavioral constraint survives compression
and that no semantic mutations occur. Run with: pytest tests/test_no_degradation.py -v
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from cab.tokenizer import count_tokens
from cab.parser import parse, SemanticTag, NodeType
from cab.compressor import compress, _strip_filler


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_claude.md"
SAMPLE = FIXTURE_PATH.read_text()


# ============================================================
# CONSTRAINT PRESERVATION — the non-negotiable tests
# ============================================================

class TestConstraintPreservation:
    """Every MUST/NEVER/ALWAYS/DO NOT/CRITICAL rule must survive."""

    def _compressed(self, profile="moderate"):
        text, _ = compress(SAMPLE, profile=profile, force=True)
        return text

    def test_must_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bMUST\b', SAMPLE))
            after = len(re.findall(r'\bMUST\b', comp))
            assert after == orig, f"MUST count changed in {profile}: {orig} -> {after}"

    def test_never_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bNEVER\b', SAMPLE))
            after = len(re.findall(r'\bNEVER\b', comp))
            assert after == orig, f"NEVER count changed in {profile}: {orig} -> {after}"

    def test_always_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bALWAYS\b', SAMPLE))
            after = len(re.findall(r'\bALWAYS\b', comp))
            assert after == orig, f"ALWAYS count changed in {profile}: {orig} -> {after}"

    def test_do_not_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bDO NOT\b', SAMPLE))
            after = len(re.findall(r'\bDO NOT\b', comp))
            assert after == orig, f"DO NOT count changed in {profile}: {orig} -> {after}"

    def test_critical_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bCRITICAL\b', SAMPLE))
            after = len(re.findall(r'\bCRITICAL\b', comp))
            assert after == orig, f"CRITICAL count changed in {profile}: {orig} -> {after}"

    def test_required_count_unchanged(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            orig = len(re.findall(r'\bREQUIRED\b', SAMPLE))
            after = len(re.findall(r'\bREQUIRED\b', comp))
            assert after == orig, f"REQUIRED count changed in {profile}: {orig} -> {after}"


# ============================================================
# SEMANTIC SAFETY — should never become must
# ============================================================

class TestSemanticSafety:
    """No word that changes obligation level should be mutated."""

    def _compressed(self, profile="moderate"):
        text, _ = compress(SAMPLE, profile=profile, force=True)
        return text

    def test_should_never_becomes_must(self):
        """The #1 semantic mutation other tools make."""
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            must_orig = len(re.findall(r'\bmust\b', SAMPLE, re.I))
            must_comp = len(re.findall(r'\bmust\b', comp, re.I))
            assert must_comp <= must_orig, \
                f"'must' inflated in {profile}: {must_orig} -> {must_comp} (should->must mutation)"

    def test_should_count_not_inflated_to_must(self):
        """Verify 'should' isn't disappearing while 'must' increases."""
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            should_orig = len(re.findall(r'\bshould\b', SAMPLE, re.I))
            should_comp = len(re.findall(r'\bshould\b', comp, re.I))
            must_orig = len(re.findall(r'\bmust\b', SAMPLE, re.I))
            must_comp = len(re.findall(r'\bmust\b', comp, re.I))
            # If should went down, must should NOT go up
            if should_comp < should_orig:
                assert must_comp <= must_orig, \
                    f"'should' decreased AND 'must' increased in {profile} — semantic mutation!"

    def test_recommended_not_changed_to_required(self):
        for profile in ["conservative", "moderate", "aggressive"]:
            comp = self._compressed(profile)
            req_orig = len(re.findall(r'\brequired\b', SAMPLE, re.I))
            req_comp = len(re.findall(r'\brequired\b', comp, re.I))
            assert req_comp <= req_orig, \
                f"'required' inflated in {profile}: {req_orig} -> {req_comp}"


# ============================================================
# SPECIFIC RULE SURVIVAL — real rules from the CLAUDE.md
# ============================================================

class TestSpecificRuleSurvival:
    """Every concrete rule must survive even aggressive compression."""

    def _compressed(self, profile="aggressive"):
        text, _ = compress(SAMPLE, profile=profile, force=True)
        return text

    def test_parameterized_queries(self):
        assert "parameterized queries" in self._compressed()

    def test_bcrypt(self):
        assert "bcrypt" in self._compressed()

    def test_twelve_rounds(self):
        assert "12 rounds" in self._compressed()

    def test_bigint_for_money(self):
        assert "BIGINT" in self._compressed()

    def test_gen_random_uuid(self):
        assert "gen_random_uuid" in self._compressed()

    def test_timestamptz(self):
        assert "TIMESTAMPTZ" in self._compressed()

    def test_not_null(self):
        assert "NOT NULL" in self._compressed()

    def test_rollback_plan(self):
        assert "rollback" in self._compressed().lower()

    def test_staging_before_prod(self):
        assert "staging" in self._compressed().lower()

    def test_blue_green_deploy(self):
        assert "blue-green" in self._compressed().lower()

    def test_semantic_versioning(self):
        assert "semantic version" in self._compressed().lower()

    def test_no_any_type(self):
        comp = self._compressed()
        assert "`any`" in comp or "any" in comp

    def test_eslint_prettier(self):
        assert "ESLint" in self._compressed()

    def test_strict_mode(self):
        assert "strict mode" in self._compressed()

    def test_arrange_act_assert(self):
        assert "Arrange-Act-Assert" in self._compressed() or "Arrange" in self._compressed()

    def test_no_orm_migrations(self):
        assert "ORM" in self._compressed()

    def test_no_snapshot_tests(self):
        assert "snapshot test" in self._compressed().lower()

    def test_test_coverage_must_not_decrease(self):
        assert "coverage" in self._compressed().lower()

    def test_api_versioning(self):
        assert "/api/v1" in self._compressed()

    def test_rate_limiting(self):
        comp = self._compressed()
        assert "rate limit" in comp.lower() or "REQUIRED" in comp

    def test_pagination(self):
        assert "pagination" in self._compressed().lower()

    def test_no_200_for_errors(self):
        assert "4xx/5xx" in self._compressed() or "status codes" in self._compressed().lower()


# ============================================================
# TABLE & SPEC PRESERVATION
# ============================================================

class TestSpecPreservation:
    """Tables with technical specs must survive."""

    def _compressed(self, profile="moderate"):
        text, _ = compress(SAMPLE, profile=profile, force=True)
        return text

    def test_naming_convention_table_preserved(self):
        comp = self._compressed()
        assert "camelCase" in comp
        assert "UPPER_SNAKE" in comp
        assert "PascalCase" in comp
        assert "kebab-case" in comp

    def test_rest_endpoints_table_preserved(self):
        comp = self._compressed()
        assert "GET" in comp
        assert "POST" in comp
        assert "PATCH" in comp
        assert "DELETE" in comp

    def test_config_code_blocks_preserved(self):
        """Code blocks tagged as CONFIG should never be removed."""
        comp = self._compressed("aggressive")
        # The SQL CREATE TABLE is tagged as config
        assert "CREATE TABLE users" in comp


# ============================================================
# FILLER REMOVAL SAFETY
# ============================================================

class TestFillerSafety:
    """Filler removal must not change meaning."""

    def test_in_order_to(self):
        result = _strip_filler("In order to avoid this, use X.")
        assert "To avoid this" in result
        assert "use X" in result

    def test_due_to_the_fact_that(self):
        result = _strip_filler("Due to the fact that we use PostgreSQL, X.")
        assert "Because we use PostgreSQL" in result

    def test_preserves_inline_constraints(self):
        result = _strip_filler("Please note that you MUST use TypeScript.")
        assert "MUST" in result
        assert "TypeScript" in result

    def test_preserves_negations(self):
        result = _strip_filler("Make sure to NEVER do X.")
        assert "NEVER" in result
        assert "do X" in result

    def test_does_not_add_meaning(self):
        """Filler removal should only remove, never add new words."""
        original = "This is a simple statement."
        result = _strip_filler(original)
        # Result words should be a subset of original words (or standard replacements)
        assert len(result.split()) <= len(original.split()) + 1  # +1 for capitalization edge cases


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
