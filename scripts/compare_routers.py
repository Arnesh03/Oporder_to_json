#!/usr/bin/env python3
"""Flat router against the staged, per-table router, in both directions.

    uv run python scripts/compare_routers.py

The architectures, in the order the deck would name them:

    rules              the hand-written table of section names
    flat               one network, ten sigmoid outputs — the single-call equivalent
    staged             the same network, plus the coarse region as a feature
    experts            one small binary head per table — the per-unit equivalent
    staged + experts   both
    + rules gate       and a table with no training example defers to the rules

Reported on each direction separately, because the two fail for different reasons: held out on
OO33 a quarter of the positives belong to tables no training order contains, while held out on
the five the coverage is fine and the training set is simply small.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import neural_router as NR                  # noqa: E402
from app import staged_router as SR                  # noqa: E402
from app.grounded import routable_tables                     # noqa: E402

DATASET = ROOT / "assets/eval/router_dataset.jsonl"
OUT = ROOT / "results/neural_router_oo33"


def rule_matrix(rows, names) -> np.ndarray:
    idx = {t: i for i, t in enumerate(names)}
    m = np.zeros((len(rows), len(names)), dtype=np.float32)
    for i, r in enumerate(rows):
        for t in r.get("rule_route") or []:
            if t in idx:
                m[i, idx[t]] = 1.0
    return m


def fit_flat(rows_tr, names, *, staged_features: bool, epochs=400, seed=7, hidden=48,
             dropout=0.5, lr=1e-3, wd=1e-2, pos_cap=80.0):
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    feat = SR.featurise_staged if staged_features else NR.featurise
    x, y = feat(rows_tr), NR.labels_matrix(rows_tr, names)
    model = NR.build(x.shape[1], y.shape[1], hidden, dropout)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=wd)
    pos = y.sum(axis=0)
    pw = torch.from_numpy(
        np.clip((len(y) - pos) / np.maximum(pos, 1.0), 1.0, pos_cap).astype(np.float32))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pw)
    xt, yt = torch.from_numpy(x), torch.from_numpy(y)
    rng = np.random.default_rng(seed)
    for _ in range(epochs):
        model.train()
        order = rng.permutation(len(xt))
        for i in range(0, len(order), 32):
            sel = torch.from_numpy(order[i:i + 32])
            opt.zero_grad()
            loss_fn(model(xt[sel]), yt[sel]).backward()
            opt.step()
    model.eval()
    # thresholds on the training set only
    with torch.no_grad():
        p = torch.sigmoid(model(xt)).numpy()
    th = np.full(y.shape[1], 0.5, dtype=np.float32)
    for j in range(y.shape[1]):
        if y[:, j].sum() == 0:
            th[j] = 1.1
            continue
        best, best_t = -1.0, 0.5
        for t in np.arange(0.05, 0.96, 0.05):
            f1 = NR.prf(y[:, [j]], (p[:, [j]] >= t).astype(np.float32))["f1"]
            if f1 > best:
                best, best_t = f1, float(t)
        th[j] = best_t

    def predict(rows_te):
        with torch.no_grad():
            q = torch.sigmoid(model(torch.from_numpy(feat(rows_te)))).numpy()
        return (q >= th).astype(np.float32)

    return predict


def run_direction(train, test, names, label: str) -> list[dict]:
    y_te = NR.labels_matrix(test, names)
    y_tr = NR.labels_matrix(train, names)
    uncovered = [names[j] for j in range(len(names)) if y_tr[:, j].sum() == 0 and y_te[:, j].sum()]
    unreachable = int(sum(y_te[:, names.index(t)].sum() for t in uncovered))
    pos = int(y_te.sum())

    print("=" * 92)
    print(label)
    print("=" * 92)
    print(f"  train {len(train)} paragraphs · test {len(test)} · {pos} table-assignments to find")
    if uncovered:
        print(f"  tables with no training example: {', '.join(uncovered)} "
              f"-> {unreachable} assignments ({100 * unreachable / pos:.0f}%) unreachable by "
              f"learning; recall ceiling {100 * (pos - unreachable) / pos:.0f}%")
    print()

    results = []

    def record(name, pred):
        s = NR.prf(y_te, pred)
        results.append({"architecture": name, **s})
        print(f"  {name:<26}{s['precision']:>8.1f}{s['recall']:>8.1f}{s['f1']:>8.1f}"
              f"{s['exact_set']:>8.1f}%")

    print(f"  {'architecture':<26}{'P':>8}{'R':>8}{'F1':>8}{'exact':>9}")
    print("  " + "-" * 58)
    record("rules", rule_matrix(test, names))
    record("flat", fit_flat(train, names, staged_features=False)(test))
    record("staged", fit_flat(train, names, staged_features=True)(test))

    experts = SR.train(train, names)
    record("experts", experts.predict(test, rule_fallback=False))

    # the experts already consume the staged feature block, so "staged + experts" is the same
    # model read with the gate turned off; the gate is the only thing that differs below
    gated = experts.predict(test, rule_fallback=True)
    record("staged + experts + gate", gated)

    # The deck's own merge rule, both readings of it.
    rules = rule_matrix(test, names)
    record("rules u model", np.maximum(rules, gated))

    # Gap-fill: the rules are authoritative. The model may only add tables to a paragraph the
    # rules left empty, so every paragraph the rules already answered for is untouched.
    gap = rules.copy()
    silent = rules.sum(axis=1) == 0
    gap[silent] = np.maximum(gap[silent], gated[silent])
    record("rules + model gap-fill", gap)
    print()
    return results


def main() -> int:
    rows = NR.read_dataset(DATASET)
    names = routable_tables()
    oo33 = [r for r in rows if r["doc"] == "OO33_unprotected"]
    five = [r for r in rows if r["doc"] != "OO33_unprotected"]

    a = run_direction(five, oo33, names, "Held out: OO33  (trained on the five)")
    b = run_direction(oo33, five, names, "Held out: the five  (trained on OO33)")

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "architectures.json").write_text(
        json.dumps({"oo33_held_out": a, "five_held_out": b}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")
    print(f"written: {OUT / 'architectures.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
