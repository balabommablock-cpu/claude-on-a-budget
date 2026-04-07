"""AST-level CLAUDE.md parser.

Parses markdown into a structured tree of typed, semantically-tagged nodes.
This lets the compressor operate on meaning, not text patterns — the key
difference between AST compression and regex compression.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List


class NodeType(Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    CODE_BLOCK = "code_block"
    LIST = "list"
    TABLE = "table"
    HTML_COMMENT = "html_comment"
    HORIZONTAL_RULE = "horizontal_rule"
    BLANK = "blank"
    DIRECTIVE = "directive"


class SemanticTag(Enum):
    CONSTRAINT = "constraint"   # MUST, NEVER, ALWAYS, DO NOT, CRITICAL
    SPEC = "spec"               # Technical specifications, schemas, configs
    EXAMPLE = "example"         # Illustrative examples, demos
    DECORATION = "decoration"   # HRs, decorative comments, pure formatting
    PROSE = "prose"             # Explanatory text, descriptions
    CONFIG = "config"           # Code blocks with real configuration values
    KEEP = "keep"               # User-marked <!-- keep -->
    COMPRESS = "compress"       # User-marked <!-- compress -->


# Keywords that signal a constraint
_CONSTRAINT_KW = re.compile(
    r'\b(MUST|NEVER|ALWAYS|DO NOT|CRITICAL|REQUIRED|IMPORTANT|WARNING|FORBIDDEN)\b'
)

# Keywords that signal an example section
_EXAMPLE_KW = re.compile(
    r'(?i)\b(example|e\.g\.|for instance|demo|sample|here\'s how|here is how)\b'
)

# Config-like code block indicators
_CONFIG_KW = re.compile(
    r'(?i)(CREATE TABLE|ALTER|INSERT|SELECT|config|\.env|settings|module\.exports|export default)'
)


@dataclass
class Node:
    type: NodeType
    content: str
    tag: SemanticTag
    level: int = 0           # heading level (1-6)
    language: str = ""       # code block language
    children: List[Node] = field(default_factory=list)
    section_heading: str = ""  # nearest parent heading text

    @property
    def token_weight(self) -> str:
        """How this node type affects token budget."""
        return {
            SemanticTag.CONSTRAINT: "high",
            SemanticTag.SPEC: "high",
            SemanticTag.CONFIG: "high",
            SemanticTag.KEEP: "high",
            SemanticTag.EXAMPLE: "medium",
            SemanticTag.PROSE: "low",
            SemanticTag.DECORATION: "none",
            SemanticTag.COMPRESS: "low",
        }.get(self.tag, "low")


def _tag_paragraph(text: str, section_heading: str) -> SemanticTag:
    """Classify a paragraph by its semantic role."""
    if _CONSTRAINT_KW.search(text):
        return SemanticTag.CONSTRAINT
    if _EXAMPLE_KW.search(text) and not _CONSTRAINT_KW.search(text):
        return SemanticTag.EXAMPLE
    return SemanticTag.PROSE


def _tag_code_block(content: str, language: str, section_heading: str) -> SemanticTag:
    """Classify a code block."""
    heading_lower = section_heading.lower()
    if "example" in heading_lower or "demo" in heading_lower or "sample" in heading_lower:
        return SemanticTag.EXAMPLE
    if _CONFIG_KW.search(content):
        return SemanticTag.CONFIG
    # Second code block under same heading is likely an example
    return SemanticTag.EXAMPLE


def _tag_list(text: str) -> SemanticTag:
    """Classify a list block."""
    if _CONSTRAINT_KW.search(text):
        return SemanticTag.CONSTRAINT
    return SemanticTag.PROSE


def _tag_heading(text: str) -> SemanticTag:
    """Classify a heading."""
    lower = text.lower()
    if any(kw in lower for kw in ("example", "demo", "sample")):
        return SemanticTag.EXAMPLE
    return SemanticTag.PROSE


def parse(text: str) -> List[Node]:
    """Parse CLAUDE.md text into a list of AST nodes with semantic tags."""
    lines = text.split('\n')
    nodes: List[Node] = []
    i = 0
    current_heading = ""

    while i < len(lines):
        line = lines[i]

        # --- Directives: <!-- keep --> or <!-- compress --> ---
        if re.match(r'^\s*<!--\s*keep\s*-->\s*$', line):
            nodes.append(Node(NodeType.DIRECTIVE, line, SemanticTag.KEEP,
                              section_heading=current_heading))
            i += 1
            continue
        if re.match(r'^\s*<!--\s*compress\s*-->\s*$', line):
            nodes.append(Node(NodeType.DIRECTIVE, line, SemanticTag.COMPRESS,
                              section_heading=current_heading))
            i += 1
            continue

        # --- HTML comments ---
        if re.match(r'^\s*<!--.*-->\s*$', line):
            nodes.append(Node(NodeType.HTML_COMMENT, line, SemanticTag.DECORATION,
                              section_heading=current_heading))
            i += 1
            continue

        # --- Horizontal rules ---
        if re.match(r'^\s*([-*_])\1{2,}\s*$', line):
            nodes.append(Node(NodeType.HORIZONTAL_RULE, line, SemanticTag.DECORATION,
                              section_heading=current_heading))
            i += 1
            continue

        # --- Code blocks ---
        m = re.match(r'^(\s*)```(\w*)', line)
        if m:
            lang = m.group(2)
            block_lines = [line]
            i += 1
            while i < len(lines):
                block_lines.append(lines[i])
                if re.match(r'^\s*```\s*$', lines[i]):
                    i += 1
                    break
                i += 1
            content = '\n'.join(block_lines)
            tag = _tag_code_block(content, lang, current_heading)
            nodes.append(Node(NodeType.CODE_BLOCK, content, tag,
                              language=lang, section_heading=current_heading))
            continue

        # --- Headings ---
        m = re.match(r'^(#{1,6})\s+(.+?)(?:\s+#+)?\s*$', line)
        if m:
            level = len(m.group(1))
            heading_text = m.group(2).strip()
            current_heading = heading_text
            tag = _tag_heading(heading_text)
            nodes.append(Node(NodeType.HEADING, line, tag, level=level,
                              section_heading=current_heading))
            i += 1
            continue

        # --- Tables ---
        if re.match(r'^\s*\|', line):
            table_lines = []
            while i < len(lines) and re.match(r'^\s*\|', lines[i]):
                table_lines.append(lines[i])
                i += 1
            content = '\n'.join(table_lines)
            nodes.append(Node(NodeType.TABLE, content, SemanticTag.SPEC,
                              section_heading=current_heading))
            continue

        # --- Lists ---
        if re.match(r'^\s*[-*+]\s|^\s*\d+\.\s', line):
            list_lines = []
            while i < len(lines) and (
                re.match(r'^\s*[-*+]\s|^\s*\d+\.\s', lines[i]) or
                (lines[i].strip() and lines[i].startswith('  '))
            ):
                list_lines.append(lines[i])
                i += 1
            content = '\n'.join(list_lines)
            tag = _tag_list(content)
            nodes.append(Node(NodeType.LIST, content, tag,
                              section_heading=current_heading))
            continue

        # --- Blank lines ---
        if not line.strip():
            nodes.append(Node(NodeType.BLANK, line, SemanticTag.DECORATION,
                              section_heading=current_heading))
            i += 1
            continue

        # --- Paragraphs (collect consecutive non-blank lines) ---
        para_lines = []
        while i < len(lines) and lines[i].strip() and not any([
            re.match(r'^#{1,6}\s', lines[i]),
            re.match(r'^\s*```', lines[i]),
            re.match(r'^\s*\|', lines[i]),
            re.match(r'^\s*[-*+]\s|^\s*\d+\.\s', lines[i]),
            re.match(r'^\s*<!--', lines[i]),
            re.match(r'^\s*([-*_])\1{2,}\s*$', lines[i]),
        ]):
            para_lines.append(lines[i])
            i += 1
        content = '\n'.join(para_lines)
        tag = _tag_paragraph(content, current_heading)
        nodes.append(Node(NodeType.PARAGRAPH, content, tag,
                          section_heading=current_heading))

    return nodes


def unparse(nodes: List[Node]) -> str:
    """Reconstruct markdown from AST nodes."""
    parts = []
    for node in nodes:
        parts.append(node.content)
    return '\n'.join(parts)


def summarize(nodes: List[Node]) -> dict:
    """Return a summary of node types and tags in the AST."""
    type_counts = {}
    tag_counts = {}
    for node in nodes:
        type_counts[node.type.value] = type_counts.get(node.type.value, 0) + 1
        tag_counts[node.tag.value] = tag_counts.get(node.tag.value, 0) + 1
    return {"node_types": type_counts, "semantic_tags": tag_counts, "total_nodes": len(nodes)}
