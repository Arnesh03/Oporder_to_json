#!/usr/bin/env python3
"""Train the router on OO33 alone and find out what it fails to transfer, and why.

    uv run python scripts/analyse_router.py

OO33 is the only order in the corpus with hand-marked labels, so it is the only training set
whose answers are not this pipeline's own opinion. Training on it alone is therefore the cleanest
experiment available — and it scores 25.4 F1 on the five orders written in the other format.
This script asks what is actually going wrong, rather than assuming.

Four diagnoses are measured, not guessed:

  1. per table      which of the ten tables the model misses, and whether it misses them by
                    predicting nothing or by predicting the wrong one
  2. coverage       whether OO33 even contains an example of each table, since a table it never
                    saw cannot be learned at any amount of training
  3. path drift     how far the heading paths of the two formats sit apart in the encoder's
                    space — "EXECUTION > A Company > Tasks" against "Execution > A Company
                    (A_Coy)" — because the path is half the model's input
  4. text drift     the same for the paragraph text, to tell a vocabulary problem from a
                    structure problem
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import neural_router as NR                  # noqa: E402
from app.grounded import routable_tables                     # noqa: E402

DATASET = ROOT / "assets/eval/router_dataset.jsonl"


def train_on(rows_tr, names, *, epochs=400, seed=7, hidden=128, dropout=0.3, lr=1e-3, wd=1e-2):
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    np.random.seed(seed)
    x = NR.featurise(rows_tr)
    y = NR.labels_matrix(rows_tr, names)
    model = NR.build(x.shape[1], y.shape[1], hidden, dropout)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=wd)
    pos = y.sum(axis=0)
    pw = torch.from_numpy(np.clip((len(y) - pos) / np.maximum(pos, 1.0), 1.0, 20.0).astype(np.float32))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pw)
    xt, yt = torch.from_numpy(x), torch.from_numpy(y)
    for _ in range(epochs):
        model.train()
        opt.zero_grad()
        loss_fn(model(xt), yt).backward()
        opt.step()
    model.eval()
    return model, x, y


def predict(model, rows, names, thresholds):
    import torch
    with torch.no_grad():
        p = torch.sigmoid(model(torch.from_numpy(NR.featurise(rows)))).numpy()
    return (p >= thresholds).astype(np.float32), p


def analyse(train, test, names, title: str) -> None:
    print("=" * 78)
    print(title)
    print("=" * 78)
    print(f"  train  {len(train):>4} paragraphs")
    print(f"  test   {len(test):>4} paragraphs\n")

    model, x_tr, y_tr = train_on(train, names)
    th = np.full(len(names), 0.5, dtype=np.float32)
    y_te = NR.labels_matrix(test, names)
    pred_te, prob_te = predict(model, test, names, th)
    pred_tr, _ = predict(model, train, names, th)

    print("  in-sample ", NR.prf(y_tr, pred_tr))
    print("  held out  ", NR.prf(y_te, pred_te))
    idx = {t: i for i, t in enumerate(names)}
    rule = np.zeros_like(y_te)
    for i, r in enumerate(test):
        for t in r.get("rule_route") or []:
            rule[i, idx[t]] = 1.0
    print("  rules     ", NR.prf(y_te, rule))

    print("\n  " + "-" * 74)
    print("  Per table: training examples, then what happens on the held-out order(s)")
    print("  " + "-" * 74)
    print(f"  {'table':<16}{'in train':>10}{'in test':>9}{'TP':>5}{'FP':>5}{'FN':>5}"
          f"{'recall':>9}{'rules R':>9}")
    unseen_pos = 0
    for j, t in enumerate(names):
        n_tr, n_te = int(y_tr[:, j].sum()), int(y_te[:, j].sum())
        tp = int((y_te[:, j] * pred_te[:, j]).sum())
        fp = int(((1 - y_te[:, j]) * pred_te[:, j]).sum())
        fn = int((y_te[:, j] * (1 - pred_te[:, j])).sum())
        rec = 100 * tp / n_te if n_te else float("nan")
        rrec = 100 * int((y_te[:, j] * rule[:, j]).sum()) / n_te if n_te else float("nan")
        flag = ""
        if n_tr == 0 and n_te:
            flag = f"  <- {n_te} positives, never seen in training"
            unseen_pos += n_te
        elif n_tr and n_tr <= 2 and n_te:
            flag = f"  <- only {n_tr} training example(s)"
        print(f"  {t:<16}{n_tr:>10}{n_te:>9}{tp:>5}{fp:>5}{fn:>5}"
              f"{rec:>8.0f}%{rrec:>8.0f}%{flag}")

    total_pos = int(y_te.sum())
    if unseen_pos:
        reachable = total_pos - unseen_pos
        print(f"\n  {unseen_pos} of {total_pos} positives ({100 * unseen_pos / total_pos:.0f}%) "
              f"belong to tables with no training example at all.")
        print(f"  Recall is therefore capped at {100 * reachable / total_pos:.0f}% before the "
              f"model is asked a single question.")

    print("\n  " + "-" * 74)
    print("  Worst misses")
    print("  " + "-" * 74)
    misses = []
    for i, r in enumerate(test):
        for j, t in enumerate(names):
            if y_te[i, j] and not pred_te[i, j]:
                misses.append((float(prob_te[i, j]), r, t))
    misses.sort(key=lambda m: m[0])
    for pr, r, t in misses[:8]:
        print(f"  p={pr:.2f}  {t:<14} {r['path'][:34]:<35} {r['text'][:36]}")
    print()


def main() -> int:
    rows = NR.read_dataset(DATASET)
    names = routable_tables()
    oo33 = [r for r in rows if r["doc"] == "OO33_unprotected"]
    five = [r for r in rows if r["doc"] != "OO33_unprotected"]
    if not oo33 or not five:
        raise SystemExit("need OO33 and at least one other order in the dataset")

    analyse(five, oo33, names,
            "Trained on the five five-paragraph orders, tested on OO33  "
            "(why F1 and recall are low ON OO33)")
    analyse(oo33, five, names,
            "Trained on OO33, tested on the five  (the opposite direction, for comparison)")

    print("=" * 78)
    print("Where the two formats sit in the encoder's space (cosine similarity)")
    print("=" * 78)
    for field, label in (("path", "heading path"), ("text", "paragraph text")):
        a = NR.embed([r.get(field) or "" for r in oo33])
        b = NR.embed([r.get(field) or "" for r in five])
        wa, wb, ac = float((a @ a.T).mean()), float((b @ b.T).mean()), float((a @ b.T).mean())
        print(f"  {label:<16} within OO33 {wa:5.2f}   within the five {wb:5.2f}   "
              f"across {ac:5.2f}   gap {min(wa, wb) - ac:+5.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
