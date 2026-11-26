#!/usr/bin/env python3
"""Run every strategy over one order and score them side by side.

    uv run python scripts/compare_strategies_v2.py OO33_unprotected
    uv run python scripts/compare_strategies_v2.py OO33_unprotected --only grounded,hybrid

The v1 comparison deck's table, rebuilt for the ten tables: field accuracy with precision beside
it, because a strategy can score well on fields while inventing rows the order never supports.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.strategies import RUNNERS, run                 # noqa: E402
from app.schema_v2 import tables, validate              # noqa: E402

EXAMPLES = ROOT / "assets/examples"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument("--only", default="", help="comma-separated subset of the strategies")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    names = [s.strip() for s in a.only.split(",") if s.strip()] or list(RUNNERS)
    src = EXAMPLES / a.doc / f"{a.doc}.docx"
    if not src.exists():
        src = EXAMPLES / a.doc / f"{a.doc}.txt"
    gold_path = EXAMPLES / a.doc / f"{a.doc}.json"
    gold = json.loads(gold_path.read_text(encoding="utf-8")) if gold_path.exists() else None

    rows = []
    for name in names:
        t0 = time.time()
        rec, mapping = run(name, str(src), doc_id=a.doc)
        ok, errors, _ = validate(rec)
        n_rows = sum(len(rec[t]) for t in tables() if isinstance(rec.get(t), list))
        metrics = None
        if gold:
            from scripts.eval_tables import score
            metrics = score(gold, rec)
        rows.append({"strategy": name, "seconds": round(time.time() - t0, 1), "valid": ok,
                     "errors": len(errors), "rows": n_rows,
                     "cells": mapping.get("summary", {}).get("cells"),
                     "hybrid": mapping.get("summary", {}).get("hybrid"),
                     "metrics": metrics})
        if a.out:
            d = Path(a.out)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{a.doc}.{name}.json").write_text(
                json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"\n{a.doc}")
    hdr = f"{'strategy':<11}{'rows':>6}{'valid':>7}{'P':>8}{'R':>8}{'F1':>8}{'fields':>9}{'secs':>8}"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        m = (r["metrics"] or {}).get("overall", {})
        pct = lambda k: f"{m[k]:.1f}" if m.get(k) is not None else "—"      # noqa: E731
        print(f"{r['strategy']:<11}{r['rows']:>6}{str(r['valid']):>7}"
              f"{pct('precision'):>8}{pct('recall'):>8}{pct('f1'):>8}{pct('fields'):>9}"
              f"{r['seconds']:>8}")
    for r in rows:
        if r.get("hybrid"):
            h = r["hybrid"]
            print(f"\nhybrid gate: roster {len(h['roster'])} unit(s); missing "
                  f"{h['missing'] or 'none'}; supplement "
                  f"{'ran' if h.get('supplement_ran') else 'did not run'}"
                  + (f", {h.get('rows_added', 0)} row(s) added" if h.get("supplement_ran") else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
