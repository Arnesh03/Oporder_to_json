#!/usr/bin/env python3
"""Benchmark single-call extraction against staged multi-call, on the same documents.

Only examples that are NOT used as few-shot exemplars are eligible: the staged prompts load
BN_OPORD_EASY_1 and BN_OPORD_EASYMED_1 gold JSON directly into the prompt, so scoring either of
them would be scoring the model's ability to copy an answer it was handed. Any number measured
on those two is meaningless, so they are excluded here rather than footnoted later.

Writes results/strategy_comparison/{results.json,report.md} and keeps going if one run fails —
a crash in one cell should cost that cell, not the ninety minutes around it.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.pipeline import (  # noqa: E402
    run_hybrid_pipeline_for_file,
    run_multicall_pipeline_for_file,
    run_pipeline_for_file,
    run_unit_agent_pipeline_for_file,
)
from scripts.eval_aligned import score as aligned_score  # noqa: E402
from scripts.battalion_opord_eval import (  # noqa: E402
    compute_mission_field_accuracy,
    compute_task_field_accuracy,
    compute_unit_field_accuracy,
)

# Baked into the staged pipeline's few-shot prompts — their gold is in the prompt.
FEW_SHOT_EXEMPLARS = {"BN_OPORD_EASY_1", "BN_OPORD_EASYMED_1"}
SECTIONS = ("fires", "sustainment", "command_and_signal", "coordinating_instructions", "annotations")
OUT_DIR = ROOT / "results" / "strategy_comparison"


def eligible_examples() -> list[str]:
    out = []
    for d in sorted((ROOT / "assets" / "examples").iterdir()):
        if not d.is_dir() or d.name in FEW_SHOT_EXEMPLARS:
            continue
        if (d / f"{d.name}.json").exists() and (d / f"{d.name}.docx").exists():
            out.append(d.name)
    return out


def score(doc_id: str, pred: dict) -> dict:
    gold = json.loads((ROOT / "assets" / "examples" / doc_id / f"{doc_id}.json").read_text())
    grouping = pred.get("grouping") or {}
    gold_grouping = gold.get("grouping") or {}
    # The `mission`/`tasks`/`units` keys below come from battalion_opord_eval, which joins on the
    # positional task_id and never looks at a predicted item with no gold counterpart. They are
    # kept so older numbers stay comparable, but they cannot see over-extraction and they punish
    # an inserted task as though every task after it were wrong. Read the `aligned_*` columns.
    a = aligned_score(gold, pred)
    return {
        "aligned_tasks_fields": a["tasks"]["fields"],
        "aligned_tasks_precision": a["tasks"]["precision"],
        "aligned_tasks_recall": a["tasks"]["recall"],
        "aligned_units_fields": a["units"]["fields"],
        "aligned_units_precision": a["units"]["precision"],
        "aligned_units_recall": a["units"]["recall"],
        "spurious": a["tasks"]["spurious"] + a["units"]["spurious"],
        "n_relations": len(grouping.get("relations") or []),
        "gold_relations": len(gold_grouping.get("relations") or []),
        "mission": round(100 * compute_mission_field_accuracy(gold, pred), 1),
        "tasks": round(100 * compute_task_field_accuracy(gold, pred), 1),
        "units": round(100 * compute_unit_field_accuracy(gold, pred), 1),
        "sections_present": sum(1 for k in SECTIONS if k in pred),
        "n_tasks": len(pred.get("tasks") or []),
        "n_units": len(grouping.get("units") or []),
        "n_phases": len(pred.get("phases") or []),
    }


STRATEGIES = ("single", "multicall", "units", "hybrid")


def run_one(strategy: str, doc_id: str) -> dict:
    fn = {
        "single": run_pipeline_for_file,
        "multicall": run_multicall_pipeline_for_file,
        "units": run_unit_agent_pipeline_for_file,
        "hybrid": run_hybrid_pipeline_for_file,
    }[strategy]
    started = time.time()
    try:
        pred = fn(doc_id)
        row = {"strategy": strategy, "doc_id": doc_id, "ok": True,
               "elapsed_s": round(time.time() - started, 1), **score(doc_id, pred)}
    except Exception as e:
        row = {"strategy": strategy, "doc_id": doc_id, "ok": False,
               "elapsed_s": round(time.time() - started, 1),
               "error": f"{type(e).__name__}: {e}"}
        traceback.print_exc()
    print(f"[{strategy:8}] {doc_id:22} -> {json.dumps({k: v for k, v in row.items() if k not in ('strategy', 'doc_id')})}",
          flush=True)
    return row


def mean(rows: list[dict], key: str) -> float | None:
    vals = [r[key] for r in rows if r.get("ok") and key in r]
    return round(sum(vals) / len(vals), 1) if vals else None


def write_report(rows: list[dict], docs: list[str]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "results.json").write_text(json.dumps(rows, indent=2))

    lines = ["# Single-call vs staged multi-call", ""]
    lines.append(f"Documents scored: {', '.join(docs)}  ")
    lines.append(f"Excluded as few-shot exemplars (their gold is inside the prompt): "
                 f"{', '.join(sorted(FEW_SHOT_EXEMPLARS))}")
    lines += ["", "Legacy `Tasks`/`Units` join on the positional task_id and ignore predicted "
                  "items with no gold counterpart, so they cannot see over-extraction and they "
                  "penalise an inserted task as if every later task were wrong. The `aligned` "
                  "columns match on content and report precision; prefer them.",
              "", "## Per document", "",
              "| Document | Strategy | Mission | Tasks | Units | aligned tasks (f/p) "
              "| aligned units (f/p) | Spurious | Sections | Seconds |",
              "|---|---|---:|---:|---:|---:|---:|---|---:|---:|"]
    for doc in docs:
        for strategy in STRATEGIES:
            r = next((x for x in rows if x["doc_id"] == doc and x["strategy"] == strategy), None)
            if not r:
                continue
            if not r.get("ok"):
                lines.append(f"| {doc} | {strategy} | — | — | — | — | failed: {r.get('error', '')[:40]} |")
            else:
                lines.append(
                    f"| {doc} | {strategy} | {r['mission']}% | {r['tasks']}% | {r['units']}% "
                    f"| {r['aligned_tasks_fields']}% / {r['aligned_tasks_precision']}% "
                    f"| {r['aligned_units_fields']}% / {r['aligned_units_precision']}% "
                    f"| {', '.join(r.get('spurious') or []) or '—'} "
                    f"| {r['sections_present']}/5 | {r['elapsed_s']} |")

    lines += ["", "## Mean over documents that both strategies completed", "",
              "| Strategy | Mission | Tasks | Units | aligned tasks (f/p) | aligned units (f/p) "
              "| Sections | Seconds |", "|---|---:|---:|---:|---:|---:|---:|---:|"]
    both = {d for d in docs
            if all(any(x["doc_id"] == d and x["strategy"] == s and x.get("ok") for x in rows)
                   for s in STRATEGIES)}
    for strategy in STRATEGIES:
        sub = [r for r in rows if r["strategy"] == strategy and r["doc_id"] in both and r.get("ok")]
        if not sub:
            continue
        lines.append(
            f"| {strategy} | {mean(sub, 'mission')}% | {mean(sub, 'tasks')}% | {mean(sub, 'units')}% "
            f"| {mean(sub, 'aligned_tasks_fields')}% / {mean(sub, 'aligned_tasks_precision')}% "
            f"| {mean(sub, 'aligned_units_fields')}% / {mean(sub, 'aligned_units_precision')}% "
            f"| {mean(sub, 'sections_present')}/5 | {mean(sub, 'elapsed_s')} |")
    if len(both) < len(docs):
        lines += ["", f"Note: {len(docs) - len(both)} document(s) are excluded from the means because "
                      "one strategy failed on them; a mean over different document sets would not be a "
                      "comparison."]
    (OUT_DIR / "report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[-14:]), flush=True)
    print(f"\nwrote {OUT_DIR/'report.md'}", flush=True)


def main() -> None:
    docs = eligible_examples()
    print(f"scoring {len(docs)} document(s): {', '.join(docs)}", flush=True)
    print(f"excluded as few-shot: {', '.join(sorted(FEW_SHOT_EXEMPLARS))}\n", flush=True)
    rows = []
    for doc in docs:
        for strategy in STRATEGIES:
            rows.append(run_one(strategy, doc))
            write_report(rows, docs)  # checkpoint, so a later crash never loses earlier cells
    write_report(rows, docs)


if __name__ == "__main__":
    main()
