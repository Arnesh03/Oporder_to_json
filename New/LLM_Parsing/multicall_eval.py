from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from assets.validators import battalion_schema_shape_validator as bshape
from assets.validators import battalion_schema_validator as bsem


ROOT = Path(__file__).resolve().parents[1]


def equal_values(a: Any, b: Any) -> bool:
    return a == b


def compute_mission_field_accuracy(gold: dict[str, Any], pred: dict[str, Any]) -> float:
    g = gold.get("mission", {}) or {}
    p = pred.get("mission", {}) or {}

    fields = ["unit", "task_verb", "objectives", "purpose"]
    time_fields = ["kind", "reference", "offset_minutes", "start_iso", "end_iso"]

    total = 0
    correct = 0

    for field in fields:
        total += 1
        if equal_values(g.get(field), p.get(field)):
            correct += 1

    g_time = g.get("time", {}) or {}
    p_time = p.get("time", {}) or {}

    for field in time_fields:
        total += 1
        if equal_values(g_time.get(field), p_time.get(field)):
            correct += 1

    return float(correct) / total if total else 0.0


def compute_task_field_accuracy(gold: dict[str, Any], pred: dict[str, Any]) -> float:
    g_tasks = {
        task.get("task_id"): task
        for task in gold.get("tasks", [])
        if task.get("task_id")
    }

    p_tasks = {
        task.get("task_id"): task
        for task in pred.get("tasks", [])
        if task.get("task_id")
    }

    fields = ["unit", "task_verb", "task_type", "phase_id", "is_main_effort"]
    time_fields = ["kind", "reference", "offset_minutes", "start_iso", "end_iso"]

    total = 0
    correct = 0

    for task_id, gold_task in g_tasks.items():
        pred_task = p_tasks.get(task_id)

        for field in fields:
            total += 1
            if pred_task is not None and equal_values(gold_task.get(field), pred_task.get(field)):
                correct += 1

        g_time = gold_task.get("time", {}) or {}
        p_time = (pred_task.get("time", {}) if pred_task else {}) or {}

        for field in time_fields:
            total += 1
            if pred_task is not None and equal_values(g_time.get(field), p_time.get(field)):
                correct += 1

    return float(correct) / total if total else 0.0


def compute_unit_field_accuracy(gold: dict[str, Any], pred: dict[str, Any]) -> float:
    g_units = {
        unit.get("unit_id"): unit
        for unit in (gold.get("grouping", {}) or {}).get("units", [])
        if unit.get("unit_id")
    }

    p_units = {
        unit.get("unit_id"): unit
        for unit in (pred.get("grouping", {}) or {}).get("units", [])
        if unit.get("unit_id")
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

    for unit_id, gold_unit in g_units.items():
        pred_unit = p_units.get(unit_id)

        for field in fields:
            total += 1
            if pred_unit is not None and equal_values(gold_unit.get(field), pred_unit.get(field)):
                correct += 1

    return float(correct) / total if total else 0.0


def compute_shape_errors(pred: dict[str, Any]) -> int:
    schema_path = ROOT / "assets" / "schema" / "battalion_opord_schema_v1.json"

    import json

    schema_template = json.loads(schema_path.read_text(encoding="utf-8"))

    errors = []
    bshape.validate_shape(schema_template, pred, path="", errors=errors)

    return len(errors)


def compute_semantic_errors_warnings(pred: dict[str, Any]) -> tuple[int, int]:
    lexicon_path = ROOT / "assets" / "lexicon" / "battalion_opord_lexicon_v1.json"

    import json

    lexicon = json.loads(lexicon_path.read_text(encoding="utf-8"))

    try:
        errors, warnings = bsem.validate_document(pred, lexicon)
        return len(errors), len(warnings)
    except Exception:
        return 200, 0


def exp_score(num_errors: int, alpha: float) -> float:
    return float(math.exp(-alpha * num_errors))


def evaluate_multicall_prediction(
    *,
    gold: dict[str, Any],
    pred: dict[str, Any],
    alpha_shape: float = 0.02,
    alpha_sem: float = 0.02,
    alpha_warn: float = 0.01,
) -> dict[str, Any]:
    shape_errors = compute_shape_errors(pred)
    semantic_errors, semantic_warnings = compute_semantic_errors_warnings(pred)

    shape_error_score = exp_score(shape_errors, alpha_shape)
    semantic_error_score = exp_score(semantic_errors, alpha_sem)
    semantic_warning_score = exp_score(semantic_warnings, alpha_warn)

    mission_acc = compute_mission_field_accuracy(gold, pred)
    task_acc = compute_task_field_accuracy(gold, pred)
    unit_acc = compute_unit_field_accuracy(gold, pred)

    exp_overall = shape_error_score * semantic_error_score * semantic_warning_score

    return {
        "shape_errors": shape_errors,
        "semantic_errors": semantic_errors,
        "semantic_warnings": semantic_warnings,
        "shape_error_score": shape_error_score,
        "semantic_error_score": semantic_error_score,
        "semantic_warning_score": semantic_warning_score,
        "mission_field_accuracy": mission_acc,
        "task_field_accuracy": task_acc,
        "unit_field_accuracy": unit_acc,
        "exp_score": exp_overall,
    }