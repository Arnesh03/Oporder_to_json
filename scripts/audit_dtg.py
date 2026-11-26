#!/usr/bin/env python3
"""Audit every date-time group in a record, table by table, against the order it came from.

    uv run python scripts/audit_dtg.py OO33_unprotected --dir results/grounded

Two questions, asked separately, because they fail in opposite directions:

  CORRECTNESS  every DTG attribute that has a value — is that value what the paragraph it cites
               actually says? A value the cited paragraph does not contain is invented.
  COMPLETENESS every paragraph that states a time — did any DTG attribute pick it up? A time the
               order states and the record drops is a silent loss, and no score catches it,
               because the gold may not record it either.

A paragraph can state a time that the schema has nowhere to put: PhaseInfo has UnitName, PhNumer
and Task and no time attribute at all, so the deadline in "Phase 1. A and B companies will capture
North and East respectively by 0130 hrs 11 Feb 25" has no home. That is a property of the
specification, not a defect in the extractor, and the audit reports it as its own category rather
than as a miss.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import dtg as dtg_grammar                      # noqa: E402
from app.doc_blocks import segment                      # noqa: E402
from app.grounded import contains, subsequence          # noqa: E402
from app.schema_v2 import lexicon, tables               # noqa: E402

EXAMPLES = ROOT / "assets/examples"

# A line that opens with a phase label states that phase's timing, not a unit's.
_PHASE_HEAD = __import__("re").compile(r"^\s*phase\s*[-–]?\s*\d+\s*[.:)]", __import__("re").I)

# Attributes that hold a time. Grouping.DTG is typed String by the specification but holds the
# same kind of value, so it is audited with the rest.
EXTRA_TIME_FIELDS = {("Grouping", "DTG")}


def time_fields() -> dict[str, list[str]]:
    types = lexicon()["field_types"]
    out: dict[str, list[str]] = {}
    for table in tables():
        fields = [f for f, t in types[table].items()
                  if t == "DTG" or (table, f) in EXTRA_TIME_FIELDS]
        if fields:
            out[table] = fields
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("--dir", default=".grounded_out",
                    help="directory holding <doc>.json and <doc>.mapping.json")
    a = ap.parse_args()

    out_dir = Path(a.dir)
    rec = json.loads((out_dir / f"{a.doc}.json").read_text(encoding="utf-8"))
    mapping = json.loads((out_dir / f"{a.doc}.mapping.json").read_text(encoding="utf-8"))
    src = EXAMPLES / a.doc / f"{a.doc}.docx"
    if not src.exists():
        src = EXAMPLES / a.doc / f"{a.doc}.txt"
    blocks = {b["id"]: b for b in segment(str(src))}

    cell_src = {(c["table"], c["row"], c["field"]): c for c in mapping["cells"]}
    fields = time_fields()

    print(f"\n{'=' * 78}\n{a.doc}: date-time groups, table by table\n{'=' * 78}")
    print(f"\nAttributes that hold a time: "
          f"{', '.join(f'{t}.{f}' for t, fs in fields.items() for f in fs)}\n")

    wrong, filled, cited_blocks = [], 0, set()
    for table, names in fields.items():
        rows = rec.get(table)
        rows = [rows] if isinstance(rows, dict) else (rows or [])
        shown = False
        for i, row in enumerate(rows):
            for field in names:
                value = str(row.get(field) or "").strip()
                if not value:
                    continue
                filled += 1
                cell = cell_src.get((table, i, field))
                bid = cell["block"] if cell else ""
                block = blocks.get(bid)
                if not shown:
                    print(f"  {table}")
                    shown = True
                # The paragraph must contain the value, and the grammar must read the same thing
                # out of it. A value assembled from two spans of one paragraph (a named hour and
                # its clock time) is accepted as a subsequence.
                ok_span = bool(block) and (contains(block["text"], value)
                                           or subsequence(block["text"], value))
                # A paragraph can state several times — a compound preliminary-operations
                # sentence states one per clause — so the value has to be one of them, not the
                # first of them.
                stated = dtg_grammar.find_all(block["text"]) if block else []
                forms = {" ".join(d.labelled.split()) for d in stated}
                forms |= {" ".join(d.text.split()) for d in stated}
                # `first` composes a named hour with the clock time it defines, which `find_all`
                # reports as two separate groups; that composition is what a DTG attribute holds.
                composed = dtg_grammar.first(block["text"]) if block else None
                if composed:
                    forms.add(" ".join(composed.labelled.split()))
                ok_read = " ".join(value.split()) in forms
                mark = "ok " if ok_span else "BAD"
                note = "" if (ok_span and ok_read) else (
                    "  <- not in the cited paragraph" if not ok_span
                    else f"  <- paragraph states {sorted(forms)}" if forms
                    else "  <- paragraph states no time")
                print(f"    {mark} row {i:<2} {field:<9} {value:<26} {bid or '(no citation)':<6}"
                      f"{note}")
                if not ok_span:
                    wrong.append(f"{table}[{i}].{field} = {value!r} cites {bid or 'nothing'}")
                if bid:
                    cited_blocks.add(bid)
        if not shown:
            print(f"  {table}\n    (no time stated by this order for this table)")

    # ── completeness ──
    print(f"\n{'-' * 78}\nParagraphs that state a time\n{'-' * 78}")
    missed, housed = [], []
    by_block = {b["id"]: b for b in mapping["blocks"]}
    for bid, block in blocks.items():
        found = dtg_grammar.first(block["text"])
        if not found:
            continue
        m = by_block.get(bid, {})
        routed = m.get("routed_to") or []
        # Which table owns the time this paragraph states. A phase-prefixed line states the
        # phase's own deadline, and PhaseInfo has no attribute for a time; a situation paragraph's
        # time belongs to SitInfo/OwnSitInfo, which have none either. In both cases the value
        # survives inside a text attribute, but there is no DTG attribute it can be lifted into.
        owner = ("PhaseInfo" if _PHASE_HEAD.match(block["text"]) and "PhaseInfo" in routed
                 else next((t for t in routed if t in fields), None))
        has_time_field = owner in fields if owner else any(t in fields for t in routed)
        state = "captured" if bid in cited_blocks else (
            "NO HOME" if routed and not has_time_field else
            "not captured" if routed else "not routed")
        print(f"  {state:<13} {bid}  {found.labelled:<26} TimingType {found.timing_type}"
              f"  -> {','.join(routed) or 'no table'}")
        if state == "not captured":
            missed.append(f"{bid}: {found.labelled!r}")
        elif state == "NO HOME":
            where = owner or ",".join(routed)
            housed.append(f"{bid}: {found.labelled!r} ({where} has no time attribute)")

    print(f"\n{'=' * 78}")
    print(f"{filled} time value(s) filled; {len(wrong)} not supported by the paragraph cited.")
    for w in wrong:
        print(f"  WRONG      {w}")
    if missed:
        print(f"{len(missed)} paragraph(s) state a time that no attribute picked up:")
        for x in missed:
            print(f"  MISSED     {x}")
    if housed:
        print(f"{len(housed)} time(s) the specification has nowhere to put:")
        for x in housed:
            print(f"  NO HOME    {x}")
    if not wrong and not missed:
        print("Every time the order states is either recorded or has no attribute to go in,")
        print("and every recorded time is in the paragraph it cites.")
    return 1 if (wrong or missed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
