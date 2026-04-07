# claude-on-a-budget

Token compression for Claude Code that actually proves it works.

## The Problem

Every message you send in Claude Code loads your entire `CLAUDE.md` + memory files + skills into context. A 3,500-token CLAUDE.md across 25 messages × 5 sessions/day × 22 days = **9.6 million wasted tokens/month**.

Most "compression" tools use regex to rewrite your config and hope nothing breaks. `should be` silently becomes `must be`. Examples vanish. You're told "40% savings!" with no proof that Claude still follows your rules.

## What's Different

**Real token counting.** Uses `tiktoken cl100k_base` (±2-5% of Claude's tokenizer), not `chars/4` (±20%).

**AST-level compression.** Parses your CLAUDE.md into a structured tree — headings, constraints, examples, prose, code blocks, tables — and compresses per-type. Constraints are never touched. Prose filler is stripped. Examples are deduplicated. Decoration is removed.

**No semantic mutations.** `should` stays `should`. `need to` stays `need to`. Only structural transforms: filler removal, whitespace collapse, decoration strip.

**Diff-based review.** Shows exactly what changed. Accept or reject before anything is written.

**Behavioral regression testing.** Run 10 canonical prompts against original and compressed versions. Diff Claude's outputs. Flag any rule that got lost. The only credible way to claim "no quality loss."

**Idempotent.** Run it twice, get the same result. Compression markers prevent double-processing. `--restore` reverts from backup.

**Pluggable profiles.** Conservative (whitespace only), moderate (filler + example dedup), aggressive (strip everything non-essential).

## Install

```bash
pip install -e ".[dev]"
```

## Usage

```bash
# See what compression would do (diff output, no file changes)
cab compress CLAUDE.md --dry-run

# Compress with review
cab compress CLAUDE.md --diff

# Apply compression (creates .original.md backup)
cab compress CLAUDE.md --apply

# Choose a profile
cab compress CLAUDE.md --profile aggressive --apply

# Restore from backup
cab restore CLAUDE.md

# Audit your token spend
cab audit

# Run behavioral regression (requires ANTHROPIC_API_KEY)
cab regression CLAUDE.md

# Profile real Claude Code sessions
cab profile

# Run the demo
cab demo
```

## Compression Profiles

| Profile | What it does | Typical savings |
|---------|-------------|-----------------|
| **conservative** | Remove decoration + whitespace only | 10-20% |
| **moderate** | + strip filler prose, keep 1 example/section | 25-40% |
| **aggressive** | + remove all examples, collapse tables | 40-55% |

## How It Works

### 1. Parse into AST
```
CLAUDE.md → [Heading, Paragraph, CodeBlock, Table, List, ...]
```
Each node gets a semantic tag:
- `constraint` — MUST/NEVER/ALWAYS rules (never modified)
- `spec` — Technical specs, schemas (preserved)
- `config` — Real configuration code blocks (preserved)
- `example` — Illustrative code/text (deduplicated or removed)
- `prose` — Explanatory text (filler stripped)
- `decoration` — HRs, decorative comments (removed)
- `keep` — User-marked `<!-- keep -->` (never touched)

### 2. Per-type compression
Constraints, specs, and config are **never modified**. Only prose, examples, and decoration are compressed — and only through safe structural transforms.

### 3. Diff review
```diff
- Please note that all code should follow our established patterns.
- In order to maintain consistency, developers should adhere to:
+ All code should follow our established patterns. To maintain consistency:
```

Every change is visible. No silent rewrites.

### 4. Behavioral regression
```
[PASS] naming_convention (code_style)
       Input: 3847 -> 2201 (saved 1646)
[PASS] sql_safety (security)
       Input: 3847 -> 2201 (saved 1646)
[FAIL] deployment_rules (operations)
       ! LOST: 'rollback plan' present in original but missing in compressed
```

If a rule got lost, you'll know exactly which one.

## User Directives

Mark sections in your CLAUDE.md:

```markdown
<!-- keep -->
This section will never be compressed, regardless of profile.

<!-- compress -->
This section gets extra-aggressive treatment.
```

## Architecture

```
src/cab/
├── tokenizer.py      # tiktoken cl100k_base wrapper
├── parser.py         # Markdown → AST with semantic tags
├── compressor.py     # Per-tag compression engine
├── profiles.py       # Conservative / moderate / aggressive
├── diff_review.py    # Unified diff + change categorization
├── regression.py     # Behavioral testing against Claude API
├── profiler.py       # Real session log analysis
├── audit.py          # Token spend auditor
└── cli.py            # CLI entry point
```

## License

MIT
