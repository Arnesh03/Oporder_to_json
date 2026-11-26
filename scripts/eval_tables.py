#!/usr/bin/env python3
"""Score a v2 DB-from-Op-Order record against gold, table by table.

This keeps the two properties the v1 rebuild established and that the first scorer lacked:

  * rows are aligned by CONTENT, not by position, so a correct row found in a different place
    is still correct;
  * precision is reported, so inventing rows costs something. A table scored on recall alone
    rewards a model that emits nothing.

Each table declares the attributes that identify a row. Two rows are candidates for the same
fact when their identity attributes agree; the strongest agreements are matched first.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.schema_v2 import lexicon, tables  # noqa: E402

# What makes a row "the same fact" in each table.
IDENTITY = {
    "PrelimOpsInfo": ("UnitName", "TaskedUnit"),
    "PhaseInfo":     ("UnitName", "PhNumer"),
    "Tasking":       ("UnitName", "Phaseno"),
    "Grouping":      ("UnitName", "GroupedTo"),
    "AreaDefining":  ("AreaType", "Remarks"),
    "UnitData":      ("UnitName",),
    "SitInfo":       ("UnitName",),
    "OwnSitInfo":    ("UnitName", "SubUnit"),
    "ComdElectr":    ("HQName",),
}


def _norm(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v).lower()
    return " ".join(str(v).strip().lower().split())


# A unit is written several ways across an order and across the two records: "A_Coy",
# "A Company", "A Coy", "12_Inf_Bn", "12 Infantry Battalion (12_Inf_Bn)". Comparing those as
# raw strings scores a correct row as a miss, which is what the first run of this scorer did.
_ABBREV = {
    "coy": "company", "coys": "company", "bn": "battalion", "bns": "battalion",
    "inf": "infantry", "pl": "platoon", "pls": "platoon", "bde": "brigade",
    "regt": "regiment", "sqn": "squadron", "bty": "battery", "det": "detachment",
    "sec": "section", "div": "division", "coln": "column", "mech": "mechanized",
    "armd": "armoured", "engr": "engineer",
}
# appointment and headquarters prefixes that do not identify a different unit
_DROP = {"co", "oc", "hq", "comd", "cdr", "the"}


def _unit_key(value: Any) -> frozenset:
    """Canonical token set for a unit name, so every surface form of one unit agrees."""
    s = _norm(value)
    if not s:
        return frozenset()
    s = s.replace("(", " ").replace(")", " ").replace("_", " ").replace("-", " ")
    s = "".join(c if (c.isalnum() or c.isspace()) else " " for c in s)
    toks = []
    for tok in s.split():
        tok = _ABBREV.get(tok, tok)
        if tok in _DROP:
            continue
        toks.append(tok)
    return frozenset(toks)


def _same_unit(a: Any, b: Any) -> bool:
    ka, kb = _unit_key(a), _unit_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    # one form may carry its id alongside its name: "12 Infantry Battalion (12_Inf_Bn)"
    return ka <= kb or kb <= ka


# attributes that name a unit rather than carry free text
_UNIT_FIELDS = {"UnitName", "TaskedUnit", "GroupedTo", "GroupedUnit", "SubUnit",
                "RelatedTo", "RelatedFrom", "HQName"}


def _agree(a: Any, b: Any) -> bool:
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return True
    # a coded field may be written as its number or as its name
    lex = lexicon()
    for spec in lex.values():
        if isinstance(spec, dict) and "codes" in spec:
            for code, name in spec["codes"].items():
                if {na, nb} == {_norm(code), _norm(name)}:
                    return True
    return False


def _field_agree(field: str, a: Any, b: Any) -> bool:
    if field in _UNIT_FIELDS:
        return _same_unit(a, b) or _agree(a, b)
    return _agree(a, b)


def _identity_score(g: dict, p: dict, keys: Sequence[str]) -> int:
    return sum(1 for k in keys if _field_agree(k, g.get(k), p.get(k)))


def align(gold_rows: list[dict], pred_rows: list[dict], keys: Sequence[str]):
    cand = sorted(((_identity_score(g, p, keys), gi, pi)
                   for gi, g in enumerate(gold_rows) for pi, p in enumerate(pred_rows)),
                  key=lambda t: -t[0])
    taken_g, taken_p = {}, set()
    for strength, gi, pi in cand:
        if strength == 0 or gi in taken_g or pi in taken_p:
            continue
        taken_g[gi] = pi
        taken_p.add(pi)
    pairs = [(g, pred_rows[taken_g[gi]] if gi in taken_g else None)
             for gi, g in enumerate(gold_rows)]
    spurious = [p for pi, p in enumerate(pred_rows) if pi not in taken_p]
    return pairs, spurious


def score_table(table: str, gold: dict, pred: dict) -> dict:
    lex = lexicon()
    fields = list(lex["field_types"][table])
    is_object = lex["table_cardinality"][table] == "object"
    g_rows = [gold.get(table) or {}] if is_object else list(gold.get(table) or [])
    p_rows = [pred.get(table) or {}] if is_object else list(pred.get(table) or [])
    g_rows = [r for r in g_rows if isinstance(r, dict) and any(_norm(v) for v in r.values())]
    p_rows = [r for r in p_rows if isinstance(r, dict) and any(_norm(v) for v in r.values())]

    keys = ("UnitName",) if is_object else IDENTITY[table]
    pairs, spurious = align(g_rows, p_rows, keys)

    correct = total = 0
    for g, p in pairs:
        for f in fields:
            # an attribute gold leaves empty is not evidence either way
            if not _norm(g.get(f)):
                continue
            total += 1
            correct += bool(p is not None and _field_agree(f, g.get(f), p.get(f)))
    found = sum(1 for _, p in pairs if p is not None)
    recall = found / len(g_rows) if g_rows else 1.0
    precision = found / len(p_rows) if p_rows else (1.0 if not g_rows else 0.0)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "fields": round(100 * correct / total, 1) if total else None,
        "precision": round(100 * precision, 1),
        "recall": round(100 * recall, 1),
        "f1": round(100 * f1, 1),
        "n_gold": len(g_rows), "n_pred": len(p_rows), "n_spurious": len(spurious),
    }


def score(gold: dict, pred: dict) -> dict:
    per = {t: score_table(t, gold, pred) for t in tables()}
    scored = [s for s in per.values() if s["n_gold"]]
    def avg(k):
        vals = [s[k] for s in scored if s[k] is not None]
        return round(sum(vals) / len(vals), 1) if vals else None
    return {"tables": per,
            "overall": {"fields": avg("fields"), "precision": avg("precision"),
                        "recall": avg("recall"), "f1": avg("f1"),
                        "tables_scored": len(scored)}}


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        print("usage: eval_tables.py <gold.json> <pred.json>", file=sys.stderr)
        return 2
    g = json.loads(Path(argv[1]).read_text())
    p = json.loads(Path(argv[2]).read_text())
    r = score(g, p)
    print(f"{'table':16s} {'gold':>5s} {'pred':>5s} {'P':>7s} {'R':>7s} {'F1':>7s} {'fields':>8s}")
    for t, s in r["tables"].items():
        if not s["n_gold"] and not s["n_pred"]:
            continue
        fv = "—" if s["fields"] is None else f"{s['fields']:.1f}%"
        print(f"{t:16s} {s['n_gold']:5d} {s['n_pred']:5d} "
              f"{s['precision']:6.1f}% {s['recall']:6.1f}% {s['f1']:6.1f}% {fv:>8s}")
    o = r["overall"]
    print(f"\noverall over {o['tables_scored']} scored tables: "
          f"P={o['precision']}%  R={o['recall']}%  F1={o['f1']}%  fields={o['fields']}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
