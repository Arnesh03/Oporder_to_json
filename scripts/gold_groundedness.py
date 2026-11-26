#!/usr/bin/env python3
"""How much of each gold record can actually be found in the order it was made from.

    uv run python scripts/gold_groundedness.py

A gold record is meant to be what the order says. Where a gold value appears nowhere in the
order — not verbatim, and not even as its words in order — it cannot be extracted without
inventing it, so it is a ceiling on any extractor that refuses ungrounded values, and a reward
for any extractor that paraphrases.

This matters for reading the scores. The five BN_OPORD gold files were migrated from the v1
nested records rather than annotated against the order, and carry paraphrase from that record:
roughly a fifth to a third of their values are not in the order at all. OO33's gold was written
against the document and every value in it is verbatim. Comparing a span-verified extractor's
score on the two sets without this number in hand compares two different things.

Columns:
    string cells   non-empty text values, excluding the coded attributes (Task,
                   RelatedToPuropse, AreaType), which are classifications rather than quotations
    verbatim       appears in the order as written
    as words       every word appears, in order, but not contiguously — a clause lifted out of
                   a longer sentence
    absent         appears in neither form
"""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.doc_blocks import segment                      # noqa: E402
from app.grounded import contains, subsequence          # noqa: E402
from app.schema_v2 import tables                        # noqa: E402

EXAMPLES = ROOT / "assets/examples"
CODED = ("Task", "RelatedToPuropse", "AreaType")


def measure(doc: str) -> dict | None:
    src = EXAMPLES / doc / f"{doc}.docx"
    if not src.exists():
        src = EXAMPLES / doc / f"{doc}.txt"
    gold_path = EXAMPLES / doc / f"{doc}.json"
    if not src.exists() or not gold_path.exists():
        return None
    text = " ".join(b["text"] for b in segment(str(src)))
    gold = json.loads(gold_path.read_text(encoding="utf-8"))

    n = verbatim = words = 0
    absent: list[str] = []
    for table in tables():
        rows = gold.get(table)
        rows = [rows] if isinstance(rows, dict) else (rows or [])
        for row in rows:
            for field, value in (row or {}).items():
                if not isinstance(value, str) or not value.strip() or field in CODED:
                    continue
                n += 1
                if contains(text, value):
                    verbatim += 1
                elif subsequence(text, value):
                    words += 1
                else:
                    absent.append(f"{table}.{field} = {value[:60]!r}")
    return {"doc": doc, "cells": n, "verbatim": verbatim, "words": words,
            "absent": n - verbatim - words, "examples": absent}


def main() -> int:
    docs = sys.argv[1:] or sorted(p.name for p in EXAMPLES.iterdir()
                                  if (p / f"{p.name}.json").exists())
    print(f"{'order':<24}{'string cells':>13}{'verbatim':>10}{'as words':>10}{'absent':>8}")
    rows = [m for d in docs if (m := measure(d))]
    for m in rows:
        pct = lambda x: f"{100 * x / m['cells']:.0f}%" if m["cells"] else "—"   # noqa: E731
        print(f"{m['doc']:<24}{m['cells']:>13}{pct(m['verbatim']):>10}"
              f"{pct(m['words']):>10}{pct(m['absent']):>8}")
        for e in m["examples"][:3]:
            print(f"    not in the order: {e}")
    total = sum(m["cells"] for m in rows)
    if total:
        found = sum(m["verbatim"] + m["words"] for m in rows)
        print(f"\n{found} of {total} gold values ({100 * found / total:.0f}%) are in their order.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
