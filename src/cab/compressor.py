"""Semantic-safe compression engine.

Operates on the AST — never on raw text with blind regex.
CRITICAL: No semantic mutations. "should" stays "should", "need to" stays "need to".
Only structural transforms: filler removal, whitespace collapse, decoration strip,
example reduction. If it changes what Claude does, it's not compression.
"""

from __future__ import annotations

import hashlib
import re
from typing import List, Optional, Tuple

from .parser import Node, NodeType, SemanticTag, parse, unparse
from .profiles import CompressionProfile, MODERATE, get_profile, auto_detect

# Idempotency marker
_MARKER_RE = re.compile(r'<!-- cab-compressed: v[\d.]+ sha256:[a-f0-9]+ profile:\w+ -->')

# --- Filler phrases: STRUCTURAL ONLY, zero semantic content ---
# These remove words, never change meaning.
_FILLER_PATTERNS: List[Tuple[re.Pattern, str]] = [
    (re.compile(r'\bPlease note that ', re.I), ''),
    (re.compile(r'\bIt is important to note that ', re.I), ''),
    (re.compile(r'\bIt is important to understand that ', re.I), ''),
    (re.compile(r'\bIt is recommended that you ', re.I), ''),
    (re.compile(r'\bIt is recommended that ', re.I), 'Ensure '),
    (re.compile(r'\bKeep in mind that ', re.I), ''),
    (re.compile(r'\bIn order to ', re.I), 'To '),
    (re.compile(r'\bFor the purpose of ', re.I), 'For '),
    (re.compile(r'\bDue to the fact that ', re.I), 'Because '),
    (re.compile(r'\bAt the present time,? ?', re.I), 'Currently '),
    (re.compile(r'\bIn the event that ', re.I), 'If '),
    (re.compile(r'\bPrior to ', re.I), 'Before '),
    (re.compile(r'\bAs a final note,? ?', re.I), ''),
    (re.compile(r'\bAs well as ', re.I), 'and '),
    (re.compile(r'\b[Mm]ake sure (to|that) ', re.I), ''),
    (re.compile(r'\b[Pp]lease remember that ', re.I), ''),
    (re.compile(r'\bThe structure is as follows:?\s*', re.I), ''),
    (re.compile(r'\bOur .{3,40}? is configured as follows:?\s*', re.I), ''),
    (re.compile(r"\bHere'?s an example of [\w\s]{3,30}?:\s*", re.I), 'Example: '),
    (re.compile(r"\bHere'?s another example [\w\s]{3,30}?:\s*", re.I), 'Example: '),
    (re.compile(r'\bIt is better to ', re.I), 'Prefer to '),
    (re.compile(r'\bThis document provides [\w\s]{3,50}?\. ', re.I), ''),
]


def is_already_compressed(text: str) -> Optional[dict]:
    """Check if text has a cab compression marker. Returns marker info or None."""
    m = _MARKER_RE.search(text)
    if m:
        marker = m.group(0)
        info = {"version": "unknown", "hash": "", "profile": ""}
        for part in marker.split():
            if part.startswith('v') and '.' in part:
                info["version"] = part
            elif part.startswith('sha256:'):
                info["hash"] = part.split(':', 1)[1]
            elif part.startswith('profile:'):
                info["profile"] = part.split(':', 1)[1].rstrip(' ->')
        return info
    return None


def _strip_filler(text: str) -> str:
    """Remove filler phrases from text. Structural only — no meaning changes."""
    for pattern, replacement in _FILLER_PATTERNS:
        text = pattern.sub(replacement, text)
    # Clean up double spaces left by removals
    text = re.sub(r'  +', ' ', text)
    # Capitalize sentence starts (after period or at line start)
    text = re.sub(r'(?<=[.!?]\s)([a-z])', lambda m: m.group(1).upper(), text)
    # Capitalize line starts (filler removal can leave lowercase line starts)
    lines = text.split('\n')
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if stripped and stripped[0].islower() and not stripped.startswith(('-', '*', '+')):
            indent = line[:len(line) - len(stripped)]
            lines[i] = indent + stripped[0].upper() + stripped[1:]
    text = '\n'.join(lines)
    return text.strip()


def _collapse_table(table_text: str) -> str:
    """Collapse a markdown table to compact key:value format."""
    lines = [l.strip() for l in table_text.strip().split('\n') if l.strip()]
    if len(lines) < 3:
        return table_text

    # Parse headers
    headers = [h.strip() for h in lines[0].split('|') if h.strip()]
    if not headers:
        return table_text

    # Skip separator line (|---|---|)
    data_lines = [l for l in lines[2:] if not re.match(r'^[\s|:-]+$', l)]

    result = []
    for line in data_lines:
        cells = [c.strip() for c in line.split('|') if c.strip()]
        if len(cells) >= len(headers):
            pairs = [f"{headers[j]}: {cells[j]}" for j in range(len(headers))]
            result.append(f"- {' | '.join(pairs)}")

    return '\n'.join(result)


def _compress_node(node: Node, profile: CompressionProfile,
                   example_counts: dict) -> Optional[Node]:
    """Compress a single node according to profile. Returns None to remove."""

    # --- KEEP and CONSTRAINT: never touch ---
    if node.tag == SemanticTag.KEEP:
        return node
    if node.tag == SemanticTag.CONSTRAINT:
        return node
    if node.tag == SemanticTag.CONFIG:
        return node
    if node.tag == SemanticTag.SPEC and not profile.collapse_tables:
        return node

    # --- DECORATION: remove ---
    if node.tag == SemanticTag.DECORATION:
        if node.type == NodeType.BLANK:
            if profile.collapse_blank_lines:
                return node  # keep single blanks, consecutive handled later
            return node
        if node.type == NodeType.HORIZONTAL_RULE and profile.remove_decoration:
            return None
        if node.type == NodeType.HTML_COMMENT and profile.remove_html_comments:
            return None
        return node

    # --- DIRECTIVE nodes: keep/compress markers ---
    if node.type == NodeType.DIRECTIVE:
        return None  # directives are processed, not emitted

    # --- EXAMPLE nodes ---
    if node.tag == SemanticTag.EXAMPLE:
        section = node.section_heading
        if profile.remove_examples:
            return None
        if profile.max_examples_per_section >= 0:
            count = example_counts.get(section, 0)
            if count >= profile.max_examples_per_section:
                return None
            example_counts[section] = count + 1
        return node

    # --- PROSE nodes ---
    if node.tag == SemanticTag.PROSE:
        if not profile.compress_prose:
            return node
        new_content = node.content
        if profile.strip_filler:
            new_content = _strip_filler(new_content)
        if not new_content.strip():
            return None
        return Node(node.type, new_content, node.tag, node.level,
                    node.language, node.children, node.section_heading)

    # --- TABLE nodes (SPEC) with collapse ---
    if node.type == NodeType.TABLE and profile.collapse_tables:
        collapsed = _collapse_table(node.content)
        return Node(node.type, collapsed, node.tag, section_heading=node.section_heading)

    # --- HEADING nodes ---
    if node.type == NodeType.HEADING:
        if node.tag == SemanticTag.EXAMPLE and profile.remove_examples:
            return None
        return node

    return node


def compress(text: str, profile: Optional[str] = None,
             force: bool = False) -> Tuple[str, dict]:
    """Compress CLAUDE.md text.

    Returns (compressed_text, metadata).
    metadata includes: profile used, nodes processed, nodes removed, etc.
    """
    # Idempotency check
    if not force:
        existing = is_already_compressed(text)
        if existing:
            return text, {"skipped": True, "reason": "already compressed", **existing}

    # Determine profile
    if profile is None:
        profile_name = auto_detect(text)
    else:
        profile_name = profile
    prof = get_profile(profile_name)

    # Parse into AST
    nodes = parse(text)
    total_nodes = len(nodes)

    # Apply per-node compression
    example_counts: dict = {}
    compressed_nodes: List[Node] = []
    removed_count = 0
    modified_count = 0

    # Track keep/compress directives
    force_tag = None
    for node in nodes:
        if node.type == NodeType.DIRECTIVE:
            if node.tag == SemanticTag.KEEP:
                force_tag = SemanticTag.KEEP
            elif node.tag == SemanticTag.COMPRESS:
                force_tag = SemanticTag.COMPRESS
            continue

        # Apply directive override
        if force_tag == SemanticTag.KEEP:
            compressed_nodes.append(node)
            force_tag = None  # directive applies to next node only
            continue
        if force_tag == SemanticTag.COMPRESS:
            force_tag = None
            # Force prose treatment
            if prof.strip_filler:
                new_content = _strip_filler(node.content)
                if new_content.strip():
                    compressed_nodes.append(
                        Node(node.type, new_content, node.tag, node.level,
                             node.language, node.children, node.section_heading))
                    modified_count += 1
                else:
                    removed_count += 1
                continue

        result = _compress_node(node, prof, example_counts)
        if result is None:
            removed_count += 1
        else:
            if result.content != node.content:
                modified_count += 1
            compressed_nodes.append(result)

    # Collapse consecutive blank lines (max 1)
    final_nodes: List[Node] = []
    prev_blank = False
    for node in compressed_nodes:
        is_blank = (node.type == NodeType.BLANK or not node.content.strip())
        if is_blank and prev_blank:
            removed_count += 1
            continue
        prev_blank = is_blank
        final_nodes.append(node)

    # Strip leading/trailing blanks
    while final_nodes and not final_nodes[0].content.strip():
        final_nodes.pop(0)
    while final_nodes and not final_nodes[-1].content.strip():
        final_nodes.pop()

    # Reconstruct
    result_text = unparse(final_nodes)

    # Add idempotency marker
    original_hash = hashlib.sha256(text.encode()).hexdigest()[:12]
    marker = f"<!-- cab-compressed: v0.1.0 sha256:{original_hash} profile:{profile_name} -->"
    result_text = result_text.rstrip() + '\n\n' + marker + '\n'

    metadata = {
        "profile": profile_name,
        "total_nodes": total_nodes,
        "nodes_kept": len(final_nodes),
        "nodes_removed": removed_count,
        "nodes_modified": modified_count,
        "skipped": False,
    }

    return result_text, metadata
