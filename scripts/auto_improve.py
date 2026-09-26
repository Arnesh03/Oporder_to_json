#!/usr/bin/env python3
"""
Self-improvement loop for the single-command lane.

Each round: measure accuracy on the dev split -> mine the failures into corrected examples and
rules -> re-measure with them -> keep the new working memory ONLY if it scores BETTER on a test
split that is never used for tuning. A gain on dev alone is memorisation of the mined examples, so
a tie on the held-out split is a rejection. Accepted versions are written to
assets/eval/learned_hints.json, which the prompts read on the next run: no retraining is involved.

    uv run python scripts/auto_improve.py --rounds 2 --dev 6 --test 6 --budget 40
    uv run python scripts/auto_improve.py --report-only

Accuracy follows the review feedback: only fields that have a value in the gold are counted.
Every round is appended to logs/evaluation.log and results/auto_improve/history.json.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import learned_hints  # noqa: E402
from app.llm_client import active_model_name  # noqa: E402
from scripts.eval_single_commands import DATASET, StopRun, log, run_row, summarize, _read  # noqa: E402

OUT_DIR = ROOT / "results" / "auto_improve"
STATE_PATH = OUT_DIR / "state.json"
HISTORY_PATH = OUT_DIR / "history.json"
REQUESTS_PER_COMMAND = 2  # classify + extract
MAX_CLASSIFIER_EXAMPLES, MAX_EXAMPLES_PER_BUCKET, MAX_RULES_PER_BUCKET = 6, 3, 4


def make_splits(dev_size: int, test_size: int, seed: int) -> dict:
    """Fixed dev/test rows. The test split is only ever used to confirm an improvement."""
    rows = [r for r in _read(DATASET) if r.get("gold")]  # rows with field-level ground truth
    random.Random(seed).shuffle(rows)
    return {"dev": rows[:dev_size], "test": rows[dev_size:dev_size + test_size], "seed": seed}


def measure(rows: list[dict], label: str, budget: list[int]) -> dict | None:
    """Run the pipeline over rows and return the summary; None if the budget or quota stops us."""
    records = []
    for row in rows:
        if budget[0] < REQUESTS_PER_COMMAND:
            log(f"   budget spent, stopping during {label}")
            return None
        budget[0] -= REQUESTS_PER_COMMAND
        record = run_row(row)
        if record:
            records.append(record)
    if not records:
        return None
    gold_by_id = {r["id"]: (r.get("gold") or {}) for r in rows}
    s = summarize(records, gold_by_id)
    s["records"] = records
    log(f"   {label}: field accuracy {s['field_accuracy']}% of {s['fields_scored']} fields · "
        f"classification {s['classification_accuracy']}% · schema-valid {s['schema_valid_rate']}%")
    return s


def mine(summary: dict, rows: list[dict], hints: dict) -> tuple[dict, list[str]]:
    """Turn dev failures into corrected examples and short rules; returns (candidate hints, notes)."""
    gold_by_id = {r["id"]: (r.get("gold") or {}) for r in rows}
    candidate = json.loads(json.dumps(hints))  # deep copy
    candidate.setdefault("classifier_examples", [])
    candidate.setdefault("extraction_examples", {})
    candidate.setdefault("field_rules", {})
    notes = []

    for record in summary["records"]:
        gold = gold_by_id.get(record["id"]) or {}
        if not record["correct"]:
            entry = {"command": record["command"], "bucket": record["label"]}
            if entry not in candidate["classifier_examples"]:
                candidate["classifier_examples"].insert(0, entry)
                notes.append(f"classifier example for {record['label']} ({record['id']})")
            continue
        wrong = [f for f, ok in record["fields"].items() if not ok and gold.get(f) not in (None, True)]
        if not wrong:
            continue
        bucket = record["label"]
        expected = {f: v for f, v in gold.items() if v is not True}
        example = {"command": record["command"], "expected": expected}
        examples = candidate["extraction_examples"].setdefault(bucket, [])
        if example not in examples:
            examples.insert(0, example)
            notes.append(f"{bucket} example ({record['id']}: {', '.join(wrong)})")
        rules = candidate["field_rules"].setdefault(bucket, [])
        for field in wrong:
            got = record["extracted"].get(field) if isinstance(record["extracted"], dict) else None
            rule = (f"{field}: copy the value exactly as the order writes it — here the correct value was "
                    f"\"{gold[field]}\", not \"{got}\".")
            if rule not in rules:
                rules.insert(0, rule)

    candidate["classifier_examples"] = candidate["classifier_examples"][:MAX_CLASSIFIER_EXAMPLES]
    candidate["extraction_examples"] = {b: e[:MAX_EXAMPLES_PER_BUCKET] for b, e in candidate["extraction_examples"].items()}
    candidate["field_rules"] = {b: r[:MAX_RULES_PER_BUCKET] for b, r in candidate["field_rules"].items()}
    return candidate, notes


def write_hints_file(hints: dict) -> None:
    """Put a candidate in place without bumping the accepted version (rejected ones get rolled back)."""
    learned_hints.HINTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    learned_hints.HINTS_PATH.write_text(json.dumps(hints, indent=2, ensure_ascii=False), encoding="utf-8")


def append_history(entry: dict) -> None:
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else []
    history.append(entry)
    HISTORY_PATH.write_text(json.dumps(history, indent=2, ensure_ascii=False), encoding="utf-8")


def report() -> None:
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8")) if HISTORY_PATH.exists() else []
    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    lines = ["# Self-improvement history", "",
             f"Champion: learned hints v{state.get('champion_version', 0)} · "
             f"dev {state.get('dev_score')}% · test {state.get('test_score')}%", "",
             "| Round | When | Dev accuracy | Test accuracy | Decision |", "|---|---|---|---|---|"]
    for h in history:
        lines.append(f"| {h['round']} | {h['when']} | {h.get('dev_score')}% | {h.get('test_score', '—')} | {h['decision']} |")
    (OUT_DIR / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--dev", type=int, default=6, help="commands used to measure and to mine failures")
    ap.add_argument("--test", type=int, default=6, help="held-out commands, only used to confirm an improvement")
    ap.add_argument("--budget", type=int, default=40, help="max LLM requests for this run (2 per command)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.report_only:
        return report()

    state = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    splits = state.get("splits")
    if not splits or splits.get("seed") != args.seed or len(splits["dev"]) != args.dev or len(splits["test"]) != args.test:
        splits = make_splits(args.dev, args.test, args.seed)  # asking for different splits invalidates the baselines
        state.pop("dev_score", None)
        state.pop("test_score", None)
    state["splits"] = splits
    budget = [args.budget]
    dev_score = test_score = None
    champion = learned_hints.load()
    log(f"=== AUTO-IMPROVE · backend {os.getenv('LLM_BACKEND', 'ollama').strip().lower()} · model {active_model_name()} "
        f"· dev {len(splits['dev'])} · test {len(splits['test'])} · budget {args.budget} requests "
        f"· champion hints v{champion.get('version', 0)} ===")

    try:
        # Baselines (reused from a previous run when the champion has not changed since)
        base_dev = None
        if state.get("champion_version") == champion.get("version", 0) and state.get("dev_score") is not None:
            dev_score, test_score = state["dev_score"], state["test_score"]
            log(f"   champion baseline reused: dev {dev_score}% · test {test_score}%")
        else:
            base_dev = measure(splits["dev"], "champion on dev", budget)
            base_test = measure(splits["test"], "champion on test", budget)
            if not base_dev or not base_test:
                log("=== stopped before a full baseline; rerun to continue ===")
                return
            dev_score, test_score = base_dev["field_accuracy"], base_test["field_accuracy"]
            state.update(champion_version=champion.get("version", 0), dev_score=dev_score, test_score=test_score)
            STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
            append_history({"round": 0, "when": f"{datetime.now():%Y-%m-%d %H:%M}", "dev_score": dev_score,
                            "test_score": test_score, "decision": "baseline"})

        last_dev = base_dev
        for rnd in range(1, args.rounds + 1):
            log(f"-- round {rnd}: mining dev failures --")
            if last_dev is None:
                last_dev = measure(splits["dev"], f"round {rnd} champion on dev", budget)
                if not last_dev:
                    break
                dev_score = last_dev["field_accuracy"]
            candidate, notes = mine(last_dev, splits["dev"], champion)
            if not notes:
                log("   nothing left to learn from the dev split — stopping")
                break
            log("   learned: " + "; ".join(notes[:4]) + (f" (+{len(notes) - 4} more)" if len(notes) > 4 else ""))

            write_hints_file(candidate)
            cand_dev = measure(splits["dev"], f"round {rnd} candidate on dev", budget)
            if not cand_dev:
                write_hints_file(champion)
                break
            if cand_dev["field_accuracy"] <= dev_score:
                log(f"   rejected: dev {cand_dev['field_accuracy']}% vs champion {dev_score}%")
                write_hints_file(champion)
                append_history({"round": rnd, "when": f"{datetime.now():%Y-%m-%d %H:%M}",
                                "dev_score": cand_dev["field_accuracy"], "decision": "rejected on dev"})
                last_dev = cand_dev
                continue

            cand_test = measure(splits["test"], f"round {rnd} candidate on test (held out)", budget)
            if not cand_test:
                write_hints_file(champion)
                break
            # Keep a new version only when it is better on data it never tuned against; a dev-only
            # gain is memorisation of the mined examples, so a tie on the held-out split is a rejection.
            if cand_test["field_accuracy"] <= test_score:
                log(f"   rejected: held-out test {cand_test['field_accuracy']}% is not better than champion {test_score}%")
                write_hints_file(champion)
                append_history({"round": rnd, "when": f"{datetime.now():%Y-%m-%d %H:%M}",
                                "dev_score": cand_dev["field_accuracy"], "test_score": cand_test["field_accuracy"],
                                "decision": "rejected on held-out test"})
                last_dev = cand_dev
                continue

            candidate["scores"] = {"dev": cand_dev["field_accuracy"], "test": cand_test["field_accuracy"]}
            champion = learned_hints.save(candidate)
            dev_score, test_score, last_dev = cand_dev["field_accuracy"], cand_test["field_accuracy"], cand_dev
            state.update(champion_version=champion["version"], dev_score=dev_score, test_score=test_score)
            STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
            append_history({"round": rnd, "when": f"{datetime.now():%Y-%m-%d %H:%M}", "dev_score": dev_score,
                            "test_score": test_score, "decision": f"accepted as hints v{champion['version']}"})
            log(f"   ACCEPTED as hints v{champion['version']}: dev {dev_score}% · test {test_score}%")
    except StopRun as e:
        write_hints_file(champion)
        log(f"=== stopped: {str(e)[:160]} · rerun to continue ===")

    log(f"=== AUTO-IMPROVE DONE · champion hints v{champion.get('version', 0)} · dev {dev_score}% · test {test_score}% "
        f"· {args.budget - budget[0]} requests used ===")
    report()


if __name__ == "__main__":
    main()
