import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os
import csv
import json
import io
import contextlib
import math

from app.pipeline import run_pipeline_for_file
from scripts.battalion_opord_eval import (
    load_json,
    compute_shape_errors,
    compute_semantic_errors_warnings,
    compute_mission_field_accuracy,
    compute_task_field_accuracy,
    compute_unit_field_accuracy,
    exp_score,
)
from app.logger import get_logger

logger = get_logger("batch_eval")


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "examples"
SHAPE_TEMPLATE_PATH = ROOT / "assets" / "schema" / "battalion_opord_schema_v1.json"
LEXICON_PATH = ROOT / "assets" / "lexicon" / "battalion_opord_lexicon_v1.json"


def gold_json_path(ex_id: str) -> Path:
    return ASSETS / ex_id / f"{ex_id}.json"


def docx_path(ex_id: str) -> Path:
    return ASSETS / ex_id / f"{ex_id}.docx"


def evaluate(gold: dict, pred: dict) -> dict:
    # --- counts (ints) ---
    shape_err_count = int(compute_shape_errors(pred, SHAPE_TEMPLATE_PATH))
    sem_err_count, sem_warn_count = compute_semantic_errors_warnings(pred, LEXICON_PATH)
    sem_err_count = int(sem_err_count)
    sem_warn_count = int(sem_warn_count)

    # --- accuracies (0..1) ---
    mission_acc = float(compute_mission_field_accuracy(gold, pred))
    task_acc = float(compute_task_field_accuracy(gold, pred))
    unit_acc = float(compute_unit_field_accuracy(gold, pred))

    # --- convert counts -> scores (0..1) ---
    # exp(-alpha * count) : 0 errors => 1.0, more errors => decays smoothly
    alpha_shape = float(os.getenv("EVAL_ALPHA_SHAPE", "0.35"))
    alpha_sem   = float(os.getenv("EVAL_ALPHA_SEM", "0.25"))
    alpha_warn  = float(os.getenv("EVAL_ALPHA_WARN", "0.10"))

    shape_error_score = math.exp(-alpha_shape * shape_err_count)
    semantic_error_score = math.exp(-alpha_sem * sem_err_count)
    semantic_warning_score = math.exp(-alpha_warn * sem_warn_count)

    # --- one overall penalty score (0..1) ---
    # keep your original idea, but allow separate weights too
    warn_wt  = float(os.getenv("EVAL_WARN_WEIGHT", "0.25"))
    shape_wt = float(os.getenv("EVAL_SHAPE_WEIGHT", "1.00"))
    sem_wt   = float(os.getenv("EVAL_SEM_WEIGHT", "1.00"))

    total_penalty = (shape_wt * shape_err_count) + (sem_wt * sem_err_count) + (warn_wt * sem_warn_count)

    alpha_total = float(os.getenv("EVAL_ALPHA", "0.15"))
    overall_score = exp_score(total_penalty, alpha_total)  # should return 0..1

    logger.info("Evaluation results:")
    logger.info("  Shape Errors: %d  (Score: %.3f)", shape_err_count, shape_error_score)
    logger.info("  Semantic Err: %d  (Score: %.3f)", sem_err_count, semantic_error_score)
    logger.info("  Semantic Wrn: %d  (Score: %.3f)", sem_warn_count, semantic_warning_score)
    logger.info("  Accuracies  : Mission=%.3f, Task=%.3f, Unit=%.3f", mission_acc, task_acc, unit_acc)
    logger.info("  Overall Score: %.4f (penalty: %.2f)", overall_score, total_penalty)

    return {
        # counts (easy to interpret)
        "shape_errors": shape_err_count,
        "semantic_errors": sem_err_count,
        "semantic_warnings": sem_warn_count,

        # derived per-type scores (0..1)
        "shape_error_score": float(shape_error_score),
        "semantic_error_score": float(semantic_error_score),
        "semantic_warning_score": float(semantic_warning_score),

        # field accuracies (0..1)
        "mission_field_accuracy": mission_acc,
        "task_field_accuracy": task_acc,
        "unit_field_accuracy": unit_acc,

        # overall (0..1)
        "exp_score": float(overall_score),
        "total_penalty": float(total_penalty),  # optional but useful for debugging
    }


def run_one(ex_id: str, backend: str, model: str) -> dict:
    # Configure model for THIS run
    os.environ["LLM_BACKEND"] = backend

    # For API models: full schema helps; for small local models you can set 0.
    os.environ["LLM_FULL_SCHEMA"] = os.getenv("LLM_FULL_SCHEMA", "1")

    if backend == "openrouter":
        os.environ["OPENROUTER_MODEL"] = model
    elif backend == "groq":
        os.environ["GROQ_MODEL"] = model

    # Run pipeline -> returns parsed JSON dict
    quiet = os.getenv("QUIET", "0").strip() == "1"
    if quiet:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            pred = run_pipeline_for_file(str(docx_path(ex_id)), k=6, rebuild_vs=False)
    else:
        pred = run_pipeline_for_file(str(docx_path(ex_id)), k=6, rebuild_vs=False)

    gold = load_json(str(gold_json_path(ex_id)))
    scores = evaluate(gold, pred)

    return {
        "example_id": ex_id,
        "backend": backend,
        "model": model,
        **scores,
        "error": "",
    }


def run_one_safe(ex_id: str, backend: str, model: str) -> dict:
    try:
        return run_one(ex_id, backend, model)
    except Exception as e:
        logger.error("Run failed for %s using %s:%s: %s", ex_id, backend, model, e)
        return {
            "example_id": ex_id,
            "backend": backend,
            "model": model,
            "shape_errors": "",
            "semantic_errors": "",
            "semantic_warnings": "",
            "mission_field_accuracy": "",
            "task_field_accuracy": "",
            "unit_field_accuracy": "",
            "exp_score": "",
            "error": f"{type(e).__name__}: {e}",
        }


if __name__ == "__main__":
    # Requested examples (edit or override with env)
    # EXAMPLES="BN_OPORD_EASY_3,BN_OPORD_EASYMED_2"
    ex_env = os.getenv("EXAMPLES", "BN_OPORD_EASY_3")
    examples = [x.strip() for x in ex_env.split(",") if x.strip()]

    # Models to compare (edit this list only)
    runs = [
        ("gold", "baseline"),
    ]

    rows = []
    for ex in examples:
        for backend, model in runs:
            logger.info("=== BATCH RUN: %s | %s:%s ===", ex, backend, model)
            print(f"\n=== RUN {ex} | {backend}:{model} ===")
            r = run_one_safe(ex, backend, model)
            rows.append(r)
            if r["error"]:
                print(" -> ERROR:", r["error"])
            else:
                print(
                    " -> \n",
                    f"shape_error_score={r['shape_error_score']:.4f}, \n"
                    f"semantic_error_score={r['semantic_error_score']:.4f}, \n"
                    f"semantic_warning_score={r['semantic_warning_score']:.4f}, \n"
                    f"mission_field_accuracy={r['mission_field_accuracy']:.3f}, \n"
                    f"task_field_accuracy={r['task_field_accuracy']:.3f}, \n"
                    f"unit_field_accuracy={r['unit_field_accuracy']:.3f}, \n"
                    f"penalty_exp_score={r['exp_score']:.4f}\n"
                )


    out_csv = ROOT / "results_model_eval.csv"
    fieldnames = list(rows[0].keys()) if rows else []
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    print(f"\nSaved: {out_csv}")
    # optional: also save json
    out_json = ROOT / "results_model_eval.json"
    out_json.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {out_json}")
