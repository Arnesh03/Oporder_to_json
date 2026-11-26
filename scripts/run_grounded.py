#!/usr/bin/env python3
"""Run the span-grounded extractor over an order and score it against gold.

    uv run python scripts/run_grounded.py OO33_unprotected
    uv run python scripts/run_grounded.py --all --out results/grounded

Writes <out>/<doc>.json (the record), <out>/<doc>.mapping.json (where every cell came from)
and prints the table-by-table scores. Nothing is written to the run database: this is a
measurement, not a run of the console.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EXAMPLES = ROOT / "assets/examples"


def _score(gold: dict, pred: dict) -> dict:
    from scripts.eval_tables import score
    return score(gold, pred)


def _citation_accuracy(doc: str, mapping: dict, gold_prov: dict | None) -> dict | None:
    """Of the paragraphs the record cites, how many does the hand-checked gold cite for the same
    table? Row indices differ between the two records, so this is measured per table as the
    overlap of the paragraph sets, which is what a reader of the mapping actually relies on."""
    if not gold_prov:
        return None
    out, tot_hit, tot_n = {}, 0, 0
    pred_by_table: dict[str, set] = {}
    for c in mapping["cells"]:
        if c["block"]:
            pred_by_table.setdefault(c["table"], set()).add(c["block"])
    for table, rows in (gold_prov.get("rows") or {}).items():
        want = set()
        if isinstance(rows, dict):
            want |= set(rows.get("blocks") or [])
        else:
            for r in rows:
                want |= set(r.get("cited") or [])
        got = pred_by_table.get(table, set())
        if not want:
            continue
        hit = len(want & got)
        out[table] = {"gold_paragraphs": len(want), "cited": len(got), "overlap": hit,
                      "recall": round(100 * hit / len(want), 1)}
        tot_hit += hit
        tot_n += len(want)
    out["_overall"] = {"recall": round(100 * tot_hit / tot_n, 1) if tot_n else None}
    return out


def one(doc: str, out_dir: Path, quiet: bool) -> dict:
    from app.grounded import run
    src = EXAMPLES / doc / f"{doc}.docx"
    if not src.exists():
        src = EXAMPLES / doc / f"{doc}.txt"
    if not src.exists():
        raise SystemExit(f"no .docx or .txt for {doc}")
    t0 = time.time()
    rec, mapping = run(str(src), doc_id=doc)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{doc}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out_dir / f"{doc}.mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=1) + "\n",
                                                 encoding="utf-8")

    from app.schema_v2 import validate
    ok, errors, warnings = validate(rec)
    gold_path = EXAMPLES / doc / f"{doc}.json"
    prov_path = EXAMPLES / doc / f"{doc}.provenance.json"
    metrics = _score(json.loads(gold_path.read_text()), rec) if gold_path.exists() else None
    cites = _citation_accuracy(doc, mapping, json.loads(prov_path.read_text()) if prov_path.exists() else None)

    s = mapping["summary"]
    print(f"\n{'='*72}\n{doc}   {time.time()-t0:.1f}s   valid={ok}  errors={len(errors)}  warnings={len(warnings)}")
    print(f"  {s['body_paragraphs']} body paragraphs: {s['mapped']} mapped, {s['unmapped']} not mapped")
    print(f"  {s['cells']} cells filled  {s['by_origin']}   {s['rejected']} value(s) rejected by the span check")
    if errors:
        for e in errors[:6]:
            print("   error:", e)
    if metrics:
        o = metrics["overall"]
        fld = "—" if o["fields"] is None else f"{o['fields']:.1f}"
        print(f"  overall  P {o['precision']:.1f}  R {o['recall']:.1f}  F1 {o['f1']:.1f}  fields {fld}")
        print(f"  {'table':<15}{'gold':>5}{'pred':>6}{'P':>8}{'R':>8}{'F1':>8}{'fields':>9}")
        for t, v in metrics["tables"].items():
            if not (v["n_gold"] or v["n_pred"]):
                continue
            f = "   —" if v["fields"] is None else f"{v['fields']:.1f}"
            print(f"  {t:<15}{v['n_gold']:>5}{v['n_pred']:>6}{v['precision']:>8.1f}{v['recall']:>8.1f}"
                  f"{v['f1']:>8.1f}{f:>9}")
    if cites:
        print(f"  paragraph citations recalled: {cites['_overall']['recall']}%")
    return {"doc": doc, "valid": ok, "errors": errors, "warnings": warnings,
            "metrics": metrics, "citations": cites, "summary": s}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("docs", nargs="*", default=[])
    ap.add_argument("--all", action="store_true", help="every example with a gold record")
    ap.add_argument("--out", default=str(Path(os.getenv("GROUNDED_OUT", "")) or
                                        ROOT / ".grounded_out"))
    a = ap.parse_args()
    docs = a.docs
    if a.all:
        docs = sorted(p.name for p in EXAMPLES.iterdir()
                      if (p / f"{p.name}.json").exists() and (p / f"{p.name}.docx").exists())
    if not docs:
        raise SystemExit("name an example, or pass --all")
    out = Path(a.out)
    rows = [one(d, out, False) for d in docs]
    scored = [r for r in rows if r["metrics"]]
    if len(scored) > 1:
        f1 = sum(r["metrics"]["overall"]["f1"] for r in scored) / len(scored)
        fl = [r["metrics"]["overall"]["fields"] for r in scored if r["metrics"]["overall"]["fields"] is not None]
        print(f"\n{'='*72}\nmean over {len(scored)} order(s): F1 {f1:.1f}%"
              + (f", field accuracy {sum(fl)/len(fl):.1f}%" if fl else ""))
    (out / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1, default=str) + "\n",
                                      encoding="utf-8")
    print(f"\nwritten to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
