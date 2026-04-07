# claude-on-a-budget

Full-stack token optimizer for Claude Code. Honest about caching. Proves what it claims.

## The Honest Problem

Yes, Anthropic has prompt caching. Your CLAUDE.md is cached at 90% discount after message #1. So the raw "9.6M wasted tokens" claim other tools make is misleading — the actual dollar cost of a cached system prompt is a fraction of that.

**But caching doesn't solve everything:**

1. **Conversation history is NOT cached.** It changes every message and is billed at full price. By message 25, you're sending 20,000+ tokens of history at $3/M. This is 70-85% of your actual session cost.

2. **Tool results are NOT cached.** One careless file read dumps 2,000 tokens into context that persist at full price for the rest of the conversation.

3. **Cache invalidation is real.** Edit one character in CLAUDE.md and the entire cache misses. A smaller, stable config = more cache hits over time.

4. **Latency scales with tokens.** Even cached tokens add to time-to-first-token. 600 fewer tokens = measurably faster responses.

5. **Context window is finite.** Every token your system prompt uses is one less for actual work.

This tool optimizes all three cost layers — not just the cached one.

## What's Different

**Honest about caching.** Shows cache-aware costs alongside raw token counts. Never inflates savings by ignoring the 90% discount.

**Optimizes what actually matters.** Conversation history analysis (`cab compact`) and tool waste detection (`cab analyze`) target the uncached 70-85% of your session cost.

**AST-level compression.** Parses CLAUDE.md into a structured tree — headings, constraints, examples, prose, code blocks, tables — compresses per-type. Constraints are never touched.

**No semantic mutations.** `should` stays `should`. `need to` stays `need to`. Only structural transforms.

**Behavioral regression testing.** Run 10 canonical prompts against both versions. Diff outputs. Flag any rule that got lost. The only credible way to claim "no quality loss."

**Diff-based review.** See every change before it's applied. Accept or reject.

**Idempotent.** Compression markers prevent double-processing. `--restore` reverts from backup.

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

# Full analysis — history + tools + system prompt + memory
cab analyze

# Conversation history analysis (the biggest cost driver)
cab compact
cab compact --log ~/.claude/projects/my-project/session.jsonl

# Memory file optimizer
cab memory

# Audit your token spend (system prompt only)
cab audit

# Run behavioral regression (requires ANTHROPIC_API_KEY)
cab regression CLAUDE.md

# Run the demo (honest about caching)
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
├── tokenizer.py          # tiktoken + cache-aware cost calculations
├── parser.py             # Markdown → AST with semantic tags
├── compressor.py         # Per-tag compression engine
├── profiles.py           # Conservative / moderate / aggressive
├── diff_review.py        # Unified diff + change categorization
├── compact.py            # Conversation history analyzer (the big one)
├── memory_optimizer.py   # Memory file staleness/redundancy detection
├── tool_analyzer.py      # Tool result waste detector
├── regression.py         # Behavioral testing against Claude API
├── profiler.py           # Real session log parser
├── audit.py              # Token spend auditor
└── cli.py                # CLI entry point
```

## The Cache-Aware Math

Most token tools ignore prompt caching. We don't.

```
CLAUDE.md (2,549 tokens, Sonnet):
  Message 1 (cache write):    $0.0096  ($3.75/M)
  Messages 2-25 (cache read): $0.0008 each  ($0.30/M)
  Session total:              $0.0281

After compression (1,943 tokens):
  Session total:              $0.0214
  Saved:                      $0.0067/session

That's the honest CLAUDE.md savings: ~$0.74/month on Sonnet.
```

But conversation history (NOT cached, full price):
```
  Message 1:   0 history tokens         $0.0000
  Message 10:  7,650 history tokens     $0.0230
  Message 25:  20,400 history tokens    $0.0612

  Session total: $0.3060 just for history
  That's 92% of session cost. This is what cab compact targets.
```

## License

MIT
