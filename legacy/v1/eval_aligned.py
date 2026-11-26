#!/usr/bin/env python3
"""Score extractions by content alignment, with a precision term.

Why this exists. The scorers in battalion_opord_eval.py join gold to prediction on the
*positional* task_id, and iterate over gold only. Two consequences, both measured:

    a prediction equal to the answer key                       tasks 100.0%  units 100.0%
    ... plus 20 invented units and 20 invented tasks           tasks 100.0%  units 100.0%
    ... or one correct task inserted at the front, renumbered  tasks  43.3%  units 100.0%

So over-extraction is free — the gold loop never looks at a predicted item that has no gold
counterpart — while finding one extra true task misaligns every task after it and reads as
catastrophic. Both defects push in the same direction: they favour a strategy that emits few
items in the answer key's own order, which is not the same thing as being correct.

This module fixes both:

  * alignment is by content. Gold and predicted items are matched on identity fields (unit and
    verb for a task, unit_id for a unit) by best-match, so order and id numbering do not matter.
  * precision is reported. A predicted item matching no gold item is counted as spurious, and
    item F1 is reported next to the field accuracy.

Field accuracy is still computed over matched gold items, so it stays comparable with the old
number; read it together with precision, never alone.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.battalion_opord_eval import equal_values  # noqa: E402

TASK_IDENTITY = ("unit", "task_verb")
TASK_FIELDS = ("unit", "task_verb", "task_type", "phase_id", "is_main_effort")
TASK_TIME_FIELDS = ("kind", "reference", "offset_minutes", "start_iso", "end_iso")
UNIT_IDENTITY = ("unit_id",)
UNIT_FIELDS = ("name", "echelon", "unit_type", "parent_id", "support_relationship",
               "command_relationship", "effective_from_phase", "effective_to_phase",
               "is_attachment", "specialisations")


def _identity_score(g: Dict[str, Any], p: Dict[str, Any], keys: Sequence[str]) -> int:
    """How strongly two items claim to be the same thing. 0 means they do not."""
    return sum(1 for k in keys if equal_values(g.get(k), p.get(k)))


def align(gold: List[Dict[str, Any]], pred: List[Dict[str, Any]],
          keys: Sequence[str]) -> Tuple[List[Tuple[Dict, Dict | None]], List[Dict]]:
    """Best-match gold items to predicted ones on identity fields, order ignored.

    Strongest agreements are taken first, so an exact unit+verb match wins over a unit-only
    one and neither can be stolen by a weaker pair. Returns the gold pairings (prediction None
    where gold was missed) and the predicted items nothing claimed, which are the spurious ones.
    """
    candidates = sorted(
        ((_identity_score(g, p, keys), gi, pi)
         for gi, g in enumerate(gold) for pi, p in enumerate(pred)),
        key=lambda t: -t[0])
    taken_g: Dict[int, int] = {}
    taken_p: set[int] = set()
    for strength, gi, pi in candidates:
        if strength == 0 or gi in taken_g or pi in taken_p:
            continue
        taken_g[gi] = pi
        taken_p.add(pi)
    pairs = [(g, pred[taken_g[gi]] if gi in taken_g else None) for gi, g in enumerate(gold)]
    spurious = [p for pi, p in enumerate(pred) if pi not in taken_p]
    return pairs, spurious


def _field_accuracy(pairs: List[Tuple[Dict, Dict | None]], fields: Sequence[str],
                    time_fields: Sequence[str] = ()) -> Tuple[int, int]:
    correct = total = 0
    for g, p in pairs:
        for f in fields:
            total += 1
            correct += bool(p is not None and equal_values(g.get(f), p.get(f)))
        if time_fields:
            g_t, p_t = (g.get("time") or {}), ((p.get("time") or {}) if p else {})
            for f in time_fields:
                total += 1
                correct += bool(p is not None and equal_values(g_t.get(f), p_t.get(f)))
    return correct, total


def _score(gold_items, pred_items, keys, fields, time_fields=()) -> Dict[str, Any]:
    pairs, spurious = align(gold_items, pred_items, keys)
    correct, total = _field_accuracy(pairs, fields, time_fields)
    found = sum(1 for _, p in pairs if p is not None)
    recall = found / len(gold_items) if gold_items else 1.0
    precision = found / len(pred_items) if pred_items else (1.0 if not gold_items else 0.0)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "fields": round(100 * correct / total, 1) if total else None,
        "recall": round(100 * recall, 1),
        "precision": round(100 * precision, 1),
        "f1": round(100 * f1, 1),
        "n_gold": len(gold_items),
        "n_pred": len(pred_items),
        "n_spurious": len(spurious),
        "spurious": [str(s.get("unit_id") or s.get("unit") or "?") for s in spurious],
        "missed": [str(g.get("unit_id") or g.get("unit") or "?") for g, p in pairs if p is None],
    }


def score_tasks(gold: Dict[str, Any], pred: Dict[str, Any]) -> Dict[str, Any]:
    return _score(gold.get("tasks") or [], pred.get("tasks") or [],
                  TASK_IDENTITY, TASK_FIELDS, TASK_TIME_FIELDS)


def score_units(gold: Dict[str, Any], pred: Dict[str, Any]) -> Dict[str, Any]:
    g = (gold.get("grouping") or {}).get("units") or []
    p = (pred.get("grouping") or {}).get("units") or []
    return _score(g, p, UNIT_IDENTITY, UNIT_FIELDS)


def score(gold: Dict[str, Any], pred: Dict[str, Any]) -> Dict[str, Any]:
    return {"tasks": score_tasks(gold, pred), "units": score_units(gold, pred)}


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        print("usage: eval_aligned.py <gold.json> <pred.json>", file=sys.stderr)
        return 2
    gold = json.loads(Path(argv[1]).read_text())
    pred = json.loads(Path(argv[2]).read_text())
    print(json.dumps(score(gold, pred), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
