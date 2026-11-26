"""
Stage 2 — Segment.

Turns the cleaned raw text from pipeline/ingest.py into a paragraph tree with
doctrinal node ids ("1", "1(a)", "3(d)", ...), and tags each node with the
OODB table(s) its text is a candidate source for, based on which major
doctrine section (SITUATION, MISSION, EXECUTION, ...) it falls under.

Handles two section-heading conventions, both seen in practice:
  1. Heading inline with the paragraph number on one line — what
     training/synth_generator.py produces ("1. SITUATION", "3. EXECUTION").
  2. Heading as its own bare line, separate from continuously-numbered
     paragraphs beneath it — the real doctrine format (Divisional Orders /
     "OO11"-style): "SITUATION" on its own line, then "3. An infantry
     brigade...", "4. 22 Corps...", etc. with no heading repeated per
     paragraph.

A bare (non-numbered, non-lettered) line only changes the active section —
and therefore which OODB tables get routed — when it is an *exact*
case-insensitive match against a name in MAJOR_HEADING_TABLES (see
IMPLEMENTATION_PLAN.md open question: "exact field list ... needs to come
from the OO11 doctrine reference" — this list should grow as more real
orders are seen). Every other bare line (a minor subsection label like
"Enemy"/"Own"/"General", a unit name like "41 Infantry Brigade", or a wrapped
continuation line of a paragraph) is simply appended as text to whichever
node is currently active. An earlier version of this tried to guess at
*any* capitalized bare line being a heading, purely from casing — it
misfired on a wrapped continuation line that happened to start with a
capitalized place name ("Ulm, and assist...") and silently dropped it,
which is exactly the failure this whole project exists to prevent. Matching
only exact known heading names trades a cosmetic downside (a minor heading
occasionally ends up glued onto the end of the preceding paragraph's text,
still fully visible and traceable) for the guarantee that no source text is
ever discarded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TOP_LEVEL_RE = re.compile(r"^(\d+)\.\s*(.*)$")
SUB_PARA_RE = re.compile(r"^\(([a-z0-9]+)\)\s*(.*)$")

# Table names verbatim from oodb_schema_v2.0.json / Json_1_OODB.pdf. Sections
# with no corresponding OODB table (TERRAIN, ADMINISTRATION AND LOGISTICS,
# COORDINATION INSTRUCTIONS) are still listed so they're recognized as
# section boundaries — omitting them would let their paragraphs bleed into
# whichever section came before.
MAJOR_HEADING_TABLES = {
    "TERRAIN": [],
    "SITUATION": ["SitInfo"],
    "MISSION": ["MetaData", "OwnSitInfo"],
    "EXECUTION": ["Phase Info", "Tasking", "Grouping", "Area Defining", "UnitData"],
    "PRELIMINARY OPERATIONS": ["PrelimOpsInfo"],
    "COORDINATION INSTRUCTIONS": [],
    "ADMINISTRATION AND LOGISTICS": [],
    "COMMAND AND ELECTRONICS": ["Comd&Electr"],
    "COMMAND AND SIGNAL": ["Comd&Electr"],
    "COMMAND AND SIGNALS": ["Comd&Electr"],
}


@dataclass
class Node:
    node_id: str
    section_title: str | None
    text: str
    tables: list[str] = field(default_factory=list)


def segment(raw_text: str) -> list[Node]:
    nodes: list[Node] = []
    current_major_heading: str | None = None
    active_node_id: str | None = None
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if active_node_id is not None and buf:
            text = " ".join(l.strip() for l in buf if l.strip())
            if text:
                tables = MAJOR_HEADING_TABLES.get(current_major_heading, []) if current_major_heading else []
                nodes.append(Node(node_id=active_node_id, section_title=current_major_heading, text=text, tables=tables))
        buf = []

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        m_top = TOP_LEVEL_RE.match(line)
        if m_top:
            num, text = m_top.group(1), m_top.group(2)
            heading_candidate = text.strip().upper()
            if heading_candidate in MAJOR_HEADING_TABLES:
                # convention 1: heading inline with the number ("1. SITUATION") -
                # record the heading, but keep this number active so a following
                # "(a) ..." line still nests under it, matching convention 2's
                # sub-paragraph nesting.
                flush()
                current_major_heading = heading_candidate
                active_node_id = num
                buf = []
                continue
            flush()
            active_node_id = num
            buf = [text] if text.strip() else []
            continue

        m_sub = SUB_PARA_RE.match(line)
        if m_sub and active_node_id is not None:
            letter, rest = m_sub.group(1), m_sub.group(2)
            flush()
            top_num = active_node_id.split("(")[0]
            active_node_id = f"{top_num}({letter})"
            buf = [rest] if rest.strip() else []
            continue

        if active_node_id is None:
            # nothing numbered seen yet: either header/preamble content (order
            # number, issuing HQ, DTG - convention 1's synthetic format) or a
            # bare major heading appearing before paragraph 1 (e.g. "TERRAIN" -
            # convention 2's real-doctrine format).
            upper = line.upper()
            if upper in MAJOR_HEADING_TABLES:
                current_major_heading = upper
            else:
                nodes.append(Node(node_id="MetaData", section_title=None, text=line, tables=["MetaData"]))
            continue

        upper = line.upper()
        if upper in MAJOR_HEADING_TABLES:
            flush()
            current_major_heading = upper
            continue

        buf.append(line)

    flush()
    return nodes


def nodes_by_table(nodes: list[Node]) -> dict[str, list[Node]]:
    by_table: dict[str, list[Node]] = {}
    for n in nodes:
        for t in n.tables:
            by_table.setdefault(t, []).append(n)
    return by_table


if __name__ == "__main__":
    import argparse

    # Run this as a module, not a script:
    #     python -m LLM_Parsing.oodb_pipeline.segment --help
    # The package's imports are relative, so executing the file directly
    # has no parent package and cannot resolve them.
    from .ingest import ingest

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path")
    args = ap.parse_args()
    result = ingest(args.path)
    for n in segment(result.raw_text):
        print(f"[{n.node_id}] ({n.section_title}) tables={n.tables}: {n.text[:100]}")
