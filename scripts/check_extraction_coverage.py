#!/usr/bin/env python3
"""Does what the order says actually reach the record?

Spec conformance says the shape is right. This asks a different question: of the facts that
are demonstrably in the source text, how many appear somewhere in the extracted tables.

It is deliberately crude and recall-only. It takes the things an order states unambiguously —
unit designations, phase numbers, clock times, named objectives and areas — finds them in the
text with a regex, and checks each one appears in some attribute of the record. A fact the
regex finds but the record lacks is a miss worth reading; it does not prove the converse.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.ingestion import _read_docx  # noqa: E402

PATTERNS = {
    "unit":      re.compile(r"\b([A-Z]) (?:Company|Coy)\b|\b(\d+)[ _](?:Inf|Infantry)[ _](?:Bn|Battalion)\b"),
    "phase":     re.compile(r"\bPHASE[ _](\d+)\b", re.I),
    "time":      re.compile(r"\b(\d{4}Z(?:\s+\d{1,2}\s+\w{3}\s+\d{2})?)\b"),
    "objective": re.compile(r"\b(OBJ [A-Z]+)\b"),
    "area":      re.compile(r"\b(ASSEMBLY AREA [A-Z]+|AXIS [A-Z]+|ROUTE [A-Z]+)\b"),
    "place":     re.compile(r"\b(NORTHRIDGE|SOUTHRIDGE|[A-Z]{6,})\b"),
}


def _flatten(rec) -> str:
    """Every value in the record as one lowercase blob."""
    buf = []
    def walk(v):
        if isinstance(v, dict):
            for x in v.values(): walk(x)
        elif isinstance(v, list):
            for x in v: walk(x)
        elif v not in (None, ""):
            buf.append(str(v))
    walk(rec)
    return " ".join(buf).lower()


def _norm(s: str) -> str:
    return " ".join(str(s).strip().lower().replace("_", " ").split())


def coverage(doc: str, rec: dict) -> dict:
    text = _read_docx(ROOT / f"assets/examples/{doc}/{doc}.docx")
    blob = _norm(_flatten(rec))
    out = {}
    for kind, pat in PATTERNS.items():
        found = set()
        for m in pat.finditer(text):
            val = next((g for g in m.groups() if g), None) or m.group(0)
            found.add(val.strip())
        if kind == "place":
            found = {f for f in found if f.isupper() and len(f) > 5}
        hits, misses = [], []
        for f in sorted(found):
            (hits if _norm(f) in blob else misses).append(f)
        out[kind] = {"in_order": len(found), "in_record": len(hits), "missing": misses}
    return out


def main(argv):
    if len(argv) < 2:
        print("usage: check_extraction_coverage.py <doc_id> [record.json]", file=sys.stderr)
        return 2
    doc = argv[1]
    path = Path(argv[2]) if len(argv) > 2 else ROOT / f"assets/examples/{doc}/{doc}.json"
    rec = json.loads(path.read_text())
    cov = coverage(doc, rec)
    print(f"{doc}  ({path.name})")
    tot_in = tot_hit = 0
    for kind, c in cov.items():
        tot_in += c["in_order"]; tot_hit += c["in_record"]
        pct = 100 * c["in_record"] / c["in_order"] if c["in_order"] else 100.0
        print(f"  {kind:10s} {c['in_record']:2d}/{c['in_order']:2d} in the record  {pct:5.1f}%"
              + (f"   missing: {', '.join(c['missing'][:5])}" if c["missing"] else ""))
    print(f"  {'TOTAL':10s} {tot_hit:2d}/{tot_in:2d}  "
          f"{100*tot_hit/tot_in if tot_in else 100:.1f}% of stated facts reach the record")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
