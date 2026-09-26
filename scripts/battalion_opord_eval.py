#!/usr/bin/env python3
"""
battalion_opord_eval.py (v3)

Run evaluation on:
  (1) Predicted JSON vs shape template (shape_score)
  (2) Predicted JSON vs semantic/lexicon validator (semantic_score, warning_score)
  (3) Gold JSON vs Predicted JSON field accuracies (mission/task/unit)

Usage:
  uv run python scripts/battalion_opord_eval.py GOLD.json PRED.json

Prints exactly 6 metrics:
  shape_score
  semantic_score
  warning_score
  mission_field_accuracy
  task_field_accuracy
  unit_field_accuracy
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


# Make `assets.validators` importable when this file is run directly
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from assets.validators import battalion_schema_shape_validator as bshape
from assets.validators import battalion_schema_validator as bsem



def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def equal_values(a: Any, b: Any) -> bool:
    # Treat None and "" as different (strict)
    return a == b


# ---------- Field accuracies (gold vs predicted) ----------

def compute_mission_field_accuracy(gold: Dict[str, Any], pred: Dict[str, Any]) -> float:
    g = gold.get("mission", {}) or {}
    p = pred.get("mission", {}) or {}

    fields = ["unit", "task_verb", "objectives", "purpose"]
    time_fields = ["kind", "reference", "offset_minutes", "start_iso", "end_iso"]

    total = 0
    correct = 0

    for f in fields:
        total += 1
        if equal_values(g.get(f), p.get(f)):
            correct += 1

    g_t = g.get("time", {}) or {}
    p_t = p.get("time", {}) or {}

    for f in time_fields:
        total += 1
        if equal_values(g_t.get(f), p_t.get(f)):
            correct += 1

    return float(correct) / total if total > 0 else 0.0


def compute_task_field_accuracy(gold: Dict[str, Any], pred: Dict[str, Any]) -> float:
    g_tasks = {t.get("task_id"): t for t in gold.get("tasks", []) if t.get("task_id")}
    p_tasks = {t.get("task_id"): t for t in pred.get("tasks", []) if t.get("task_id")}

    fields = ["unit", "task_verb", "task_type", "phase_id", "is_main_effort"]
    time_fields = ["kind", "reference", "offset_minutes", "start_iso", "end_iso"]

    total = 0
    correct = 0

    for task_id, g in g_tasks.items():
        p = p_tasks.get(task_id)

        for f in fields:
            total += 1
            if p is not None and equal_values(g.get(f), p.get(f)):
                correct += 1

        g_t = g.get("time", {}) or {}
        p_t = (p.get("time", {}) if p else {}) or {}

        for f in time_fields:
            total += 1
            if p is not None and equal_values(g_t.get(f), p_t.get(f)):
                correct += 1

    return float(correct) / total if total > 0 else 0.0


def compute_unit_field_accuracy(gold: Dict[str, Any], pred: Dict[str, Any]) -> float:
    g_units = {
        u.get("unit_id"): u
        for u in (gold.get("grouping", {}) or {}).get("units", [])
        if u.get("unit_id")
    }
    p_units = {
        u.get("unit_id"): u
        for u in (pred.get("grouping", {}) or {}).get("units", [])
        if u.get("unit_id")
    }

    fields = [
        "name",
        "echelon",
        "unit_type",
        "parent_id",
        "support_relationship",
        "command_relationship",
        "effective_from_phase",
        "effective_to_phase",
        "is_attachment",
        "specialisations",
    ]

    total = 0
    correct = 0

    for unit_id, g in g_units.items():
        p = p_units.get(unit_id)
        for f in fields:
            total += 1
            if p is not None and equal_values(g.get(f), p.get(f)):
                correct += 1

    return float(correct) / total if total > 0 else 0.0


# ---------- Scores from validators (predicted only) ----------

def compute_shape_errors(pred_doc: Dict[str, Any], shape_template_path: Path) -> int:
    schema_template = load_json(str(shape_template_path))
    errors: List[Tuple[str, str, str]] = []
    bshape.validate_shape(schema_template, pred_doc, path="", errors=errors)
    return len(errors)


def compute_semantic_errors_warnings(pred_doc: Dict[str, Any], lexicon_path: Path) -> Tuple[int, int]:
    lex = load_json(str(lexicon_path))
    errors, warnings = bsem.validate_document(pred_doc, lex)
    return len(errors), len(warnings)


def exp_score(num: int, alpha: float) -> float:
    # 0 errors -> 1.0 ; more errors -> exponential decay
    return float(math.exp(-alpha * num))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("gold_json", help="Path to gold/ground-truth JSON")
    ap.add_argument("pred_json", help="Path to predicted JSON")

    # Lenient defaults: ~8 errors => exp(-0.02*8) ≈ 0.85
    ap.add_argument("--alpha_shape", type=float, default=0.02, help="Decay factor for shape errors")
    ap.add_argument("--alpha_sem", type=float, default=0.02, help="Decay factor for semantic errors")
    ap.add_argument("--alpha_warn", type=float, default=0.01, help="Decay factor for warnings")

    ap.add_argument(
        "--shape_template",
        type=str,
        default=str(ROOT / "assets" / "schema" / "battalion_opord_schema_v1.json"),
        help="Path to the schema skeleton/template JSON used for shape validation",
    )
    ap.add_argument(
        "--lexicon",
        type=str,
        default=str(ROOT / "assets" / "lexicon" / "battalion_opord_lexicon_v1.json"),
        help="Path to the lexicon JSON used for semantic/lexicon validation",
    )
    ap.add_argument(
        "--out_json",
        type=str,
        default="",
        help="Optional: write the 6 metrics to this JSON file",
    )

    args = ap.parse_args()

    gold = load_json(args.gold_json)
    pred = load_json(args.pred_json)

    shape_template_path = Path(args.shape_template)
    lexicon_path = Path(args.lexicon)

    e_shape = compute_shape_errors(pred, shape_template_path)
    e_sem, w_sem = compute_semantic_errors_warnings(pred, lexicon_path)

    shape_score = exp_score(e_shape, args.alpha_shape)
    semantic_score = exp_score(e_sem, args.alpha_sem)
    warning_score = exp_score(w_sem, args.alpha_warn)

    mission_acc = compute_mission_field_accuracy(gold, pred)
    task_acc = compute_task_field_accuracy(gold, pred)
    unit_acc = compute_unit_field_accuracy(gold, pred)

    # Print exactly 6 outputs (as you requested)
    print(f"shape_score={shape_score:.6f}")
    print(f"semantic_score={semantic_score:.6f}")
    print(f"warning_score={warning_score:.6f}")
    print(f"mission_field_accuracy={mission_acc:.6f}")
    print(f"task_field_accuracy={task_acc:.6f}")
    print(f"unit_field_accuracy={unit_acc:.6f}")

    if args.out_json:
        out = {
            "shape_score": shape_score,
            "semantic_score": semantic_score,
            "warning_score": warning_score,
            "mission_field_accuracy": mission_acc,
            "task_field_accuracy": task_acc,
            "unit_field_accuracy": unit_acc,
            # keep counts too (useful for debugging, doesn't affect printed 6 lines)
            "shape_errors": e_shape,
            "semantic_errors": e_sem,
            "semantic_warnings": w_sem,
        }
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()
