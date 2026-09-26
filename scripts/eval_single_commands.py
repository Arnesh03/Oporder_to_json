#!/usr/bin/env python3
"""
Evaluate the single-command pipeline on labelled commands and log the results.

    uv run python scripts/eval_single_commands.py --limit 25                    # first 25 rows of the eval set
    uv run python scripts/eval_single_commands.py --run-name r1 --resume        # continue a stopped run
    uv run python scripts/eval_single_commands.py --run-name r1 --report-only   # rebuild report.md

Writes results/single_command_eval/<run>/results.jsonl (one line per command), summary.json and report.md,
and appends every command plus the summary to logs/evaluation.log. Commands that hit an API error
(e.g. the free-tier daily limit) are not recorded, so --resume retries them.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import learned_hints  # noqa: E402
from app.llm_client import active_model_name  # noqa: E402
from app.single_command_pipeline import run_single_command_detailed  # noqa: E402

DATASET = ROOT / "assets" / "eval" / "single_command_eval.jsonl"
RUNS_DIR = ROOT / "results" / "single_command_eval"
EVAL_LOG = ROOT / "logs" / "evaluation.log"

# Words the model may or may not repeat ("until 1800 hrs" vs "1800 hrs", "attached troops" vs "troops")
_FILLER = re.compile(r"\b(the|attached|until|till|for|by|nlt|ebnlt|before|at|from|to|via|along|eta|grid)\b")
# The schemas have overlapping time fields; accept the expected value in either one
ALIASES = {("MOVE", "eta"): ["end_time"], ("MOVE", "end_time"): ["eta"], ("CAPTURE", "time"): ["end_time"]}
EXACT_FIELDS = {"time_type"}


class StopRun(Exception):
    """Daily quota or configuration problem: retrying the next command would fail the same way."""


def log(text: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {text}"
    print(line, flush=True)
    EVAL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(EVAL_LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _norm(value) -> str:
    s = re.sub(r"[^a-z0-9.:]+", " ", str(value).lower())
    return " ".join(_FILLER.sub(" ", s).split())


def _empty(value) -> bool:
    return value in (None, "", [], {}) or str(value).strip().lower() in {"null", "none", "n/a"}


def _same(pred, gold) -> bool:
    if isinstance(gold, list):
        return isinstance(pred, list) and sorted(map(_norm, pred)) == sorted(map(_norm, gold))
    if _empty(pred):
        return False
    p, g = _norm(pred).split(), _norm(gold).split()
    common = sum((Counter(p) & Counter(g)).values())
    return p == g or (common > 0 and 2 * common / (len(p) + len(g)) >= 0.8)  # token F1 >= 0.8


def score_fields(label: str, pred: dict, gold: dict) -> dict:
    """Expected string/list -> value must match (normalized); None -> must be empty; True -> must be filled."""
    scores = {}
    for field, expected in gold.items():
        got = pred.get(field)
        if expected is None:
            # move_constraints.md says to write "current Location" when no origin is given
            scores[field] = _empty(got) or (field == "from" and _norm(got) in {"current location", "current position"})
        elif expected is True:
            scores[field] = not _empty(got)
        elif field in EXACT_FIELDS:
            scores[field] = str(got or "").strip().upper() == expected
        else:
            scores[field] = any(_same(pred.get(f), expected) for f in [field, *ALIASES.get((label, field), [])])
    return scores


def evaluate(row: dict) -> dict:
    t0 = time.time()
    res = run_single_command_detailed(row["command"], classify_fallback=False)
    correct = res["bucket"] == row["label"]
    extracted = res["extracted"] if isinstance(res["extracted"], dict) else {}
    # Fields are only scored when the bucket is right; a wrong bucket means a different schema
    fields = score_fields(row["label"], extracted, row["gold"]) if row.get("gold") and correct else {}
    return {
        "id": row["id"], "source": row["source"], "label": row["label"], "pred": res["bucket"], "correct": correct,
        "schema_valid": res["is_valid"], "validation_errors": res["validation_errors"], "fields": fields,
        "elapsed_s": round(time.time() - t0, 2), "command": row["command"], "extracted": res["extracted"],
    }


def run_row(row: dict, retries: int = 4) -> dict | None:
    """Evaluate one row, backing off on per-minute rate limits and transient errors."""
    delay = 20
    for attempt in range(retries + 1):
        try:
            return evaluate(row)
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            if re.search(r"per-day|per day|daily|API_KEY missing|Unknown LLM_BACKEND", msg, re.I):
                raise StopRun(msg) from e
            if attempt < retries and re.search(r"HTTP (429|5\d\d)|timed out|Connection", msg):
                log(f"   {row['id']} retry in {delay}s: {msg[:150]}")
                time.sleep(delay)
                delay *= 2
                continue
            log(f"   {row['id']} ERROR (not recorded, retried on --resume): {msg[:200]}")
            return None


def _line(r: dict) -> str:
    f = r["fields"]
    fields = f"fields {sum(f.values())}/{len(f)}" if f else "fields  - "
    return (f"{r['id']} {r['label']:>14} -> {r['pred']:<14} {'OK' if r['correct'] else 'XX'} | "
            f"schema {'ok ' if r['schema_valid'] else 'BAD'} | {fields} | {r['elapsed_s']:5.1f}s | {r['command'][:80]}")


def summarize(records: list[dict], gold_by_id: dict | None = None) -> dict:
    """
    Field accuracy counts only fields that have a value in the gold (review feedback: don't count
    empty fields). Fields whose gold is empty are reported apart, as empty-field discipline.
    """
    n = len(records)
    if not n:
        return {"n": 0}

    def pct(a, b):
        return round(100 * a / b, 1) if b else None

    per_label = {}
    for g in sorted({r["label"] for r in records}):
        gold_rows = [r for r in records if r["label"] == g]
        pred_rows = [r for r in records if r["pred"] == g]
        per_label[g] = {"n": len(gold_rows), "recall": pct(sum(r["correct"] for r in gold_rows), len(gold_rows)),
                        "precision": pct(sum(r["correct"] for r in pred_rows), len(pred_rows))}
    confusion = defaultdict(Counter)
    hits, empty_hits = defaultdict(lambda: [0, 0]), [0, 0]
    gold_by_id = gold_by_id or {}
    for r in records:
        confusion[r["label"]][r["pred"]] += 1
        empty_expected = {f for f, v in (gold_by_id.get(r["id"]) or {}).items() if v is None}
        for field, ok in r["fields"].items():
            if field in empty_expected:  # gold has no value here: kept out of accuracy
                empty_hits[0] += ok
                empty_hits[1] += 1
            else:
                hits[f"{r['label']}.{field}"][0] += ok
                hits[f"{r['label']}.{field}"][1] += 1
    synthetic = [r for r in records if r["source"] == "synthetic"]
    fully = [r for r in synthetic if r["correct"] and r["schema_valid"] and r["fields"] and all(r["fields"].values())]
    lat = sorted(r["elapsed_s"] for r in records)
    return {
        "n": n,
        "classification_accuracy": pct(sum(r["correct"] for r in records), n),
        "per_label": per_label,
        "confusion": {g: dict(c) for g, c in confusion.items()},
        "schema_valid_rate": pct(sum(r["schema_valid"] for r in records), n),
        "field_accuracy": pct(sum(h[0] for h in hits.values()), sum(h[1] for h in hits.values())),
        "field_accuracy_by_field": {k: pct(*v) for k, v in sorted(hits.items())},
        "fields_scored": sum(h[1] for h in hits.values()),
        "empty_field_discipline": pct(*empty_hits),
        "empty_fields_checked": empty_hits[1],
        "fully_correct_synthetic": pct(len(fully), len(synthetic)),
        "n_synthetic": len(synthetic),
        "latency_s": {"mean": round(statistics.mean(lat), 2), "median": statistics.median(lat), "max": lat[-1]},
    }


def write_report(run_dir: Path, run_name: str, model: str, s: dict, records: list[dict]) -> None:
    lat = s["latency_s"]
    out = [
        f"# Single-command evaluation · {run_name}", "",
        f"Model `{model}` · {s['n']} commands · {datetime.now():%Y-%m-%d %H:%M}", "",
        "| Metric | Value |", "|---|---|",
        f"| Classification accuracy | {s['classification_accuracy']}% |",
        f"| Schema-valid outputs | {s['schema_valid_rate']}% |",
        f"| Field accuracy — fields with a value in the gold | {s['field_accuracy']}% of {s['fields_scored']} fields |",
        f"| Fields correctly left empty (not part of accuracy) | {s['empty_field_discipline']}% of {s['empty_fields_checked']} |",
        f"| Fully correct (bucket + schema + every field) | {s['fully_correct_synthetic']}% of {s['n_synthetic']} synthetic |",
        f"| Latency mean / median / max | {lat['mean']} / {lat['median']} / {lat['max']} s |", "",
        "## Per bucket", "", "| Bucket | n | Recall | Precision |", "|---|---|---|---|",
        *[f"| {g} | {v['n']} | {v['recall']}% | {v['precision']}% |" for g, v in s["per_label"].items()], "",
        "## Confusion (rows = label, columns = predicted)", "",
    ]
    cols = sorted({p for c in s["confusion"].values() for p in c} | set(s["confusion"]))
    out += ["| label \\ predicted | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    out += [f"| {g} | " + " | ".join(str(c.get(p, 0)) for p in cols) + " |" for g, c in s["confusion"].items()]
    out += ["", "## Field accuracy", "", "| Field | Accuracy |", "|---|---|",
            *[f"| {k} | {v}% |" for k, v in s["field_accuracy_by_field"].items()], ""]
    wrong = [r for r in records if not r["correct"]]
    if wrong:
        out += ["## Misclassified", "", *[f"- `{r['id']}` {r['label']} → **{r['pred']}**: {r['command']}" for r in wrong], ""]
    invalid = [r for r in records if not r["schema_valid"]]
    if invalid:
        out += ["## Schema-invalid outputs", "",
                *[f"- `{r['id']}` ({r['pred']}): " + "; ".join(r["validation_errors"][:3]) for r in invalid], ""]
    missed = [(r, [f for f, ok in r["fields"].items() if not ok]) for r in records if r["fields"] and not all(r["fields"].values())]
    if missed:
        out += ["## Field mismatches", "", *[f"- `{r['id']}` {', '.join(fs)}: {r['command']}" for r, fs in missed], ""]
    (run_dir / "report.md").write_text("\n".join(out), encoding="utf-8")


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dataset", type=Path, default=DATASET)
    ap.add_argument("--limit", type=int, default=0, help="evaluate only the first N rows (0 = all)")
    ap.add_argument("--run-name", default="")
    ap.add_argument("--resume", action="store_true", help="skip rows already recorded for this run")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    model = active_model_name()
    run_name = args.run_name or f"{datetime.now():%Y%m%d-%H%M}_{re.sub(r'[^A-Za-z0-9.-]+', '_', model)}"
    run_dir = RUNS_DIR / run_name
    results_path = run_dir / "results.jsonl"
    if results_path.exists() and not (args.resume or args.report_only):
        sys.exit(f"{results_path} already exists: pass --resume to continue it, or choose another --run-name.")
    run_dir.mkdir(parents=True, exist_ok=True)

    dataset = _read(args.dataset)
    gold_by_id = {r["id"]: (r.get("gold") or {}) for r in dataset}

    if not args.report_only:
        rows = dataset[: args.limit] if args.limit else dataset
        done = {r["id"] for r in _read(results_path)}
        todo = [r for r in rows if r["id"] not in done]
        memory = learned_hints.load()
        memory_note = f"working memory v{memory.get('version', 0)}" if learned_hints.enabled() else "working memory off"
        log(f"=== RUN {run_name} · backend {os.getenv('LLM_BACKEND', 'ollama').strip().lower()} · model {model} · "
            f"{memory_note} · {len(todo)} commands to evaluate ({len(done)} already done) ===")
        try:
            for row in todo:
                rec = run_row(row)
                if rec:
                    with open(results_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    log(_line(rec))
        except StopRun as e:
            log(f"=== STOPPED: {str(e)[:200]} · continue later with --run-name {run_name} --resume ===")

    records = _read(results_path)
    s = summarize(records, gold_by_id)
    memory = learned_hints.load()
    (run_dir / "summary.json").write_text(json.dumps({
        "run": run_name, "model": model, "backend": os.getenv("LLM_BACKEND", "ollama").strip().lower(),
        "hints_version": memory.get("version", 0) if learned_hints.enabled() else 0,
        "scored_at": f"{datetime.now():%Y-%m-%d %H:%M}", **s}, indent=2), encoding="utf-8")
    if not s["n"]:
        log(f"=== SUMMARY {run_name}: no commands recorded ===")
        return
    write_report(run_dir, run_name, model, s, records)
    per_label = ", ".join(f"{g} {v['recall']}%" for g, v in s["per_label"].items())
    log(f"=== SUMMARY {run_name} · {s['n']} commands · classification {s['classification_accuracy']}% ({per_label}) · "
        f"schema-valid {s['schema_valid_rate']}% · field accuracy {s['field_accuracy']}% of {s['fields_scored']} "
        f"non-empty fields (empty-field discipline {s['empty_field_discipline']}% of {s['empty_fields_checked']}) · "
        f"fully correct {s['fully_correct_synthetic']}% of {s['n_synthetic']} synthetic · mean {s['latency_s']['mean']}s/command ===")
    log(f"    report: {(run_dir / 'report.md').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
