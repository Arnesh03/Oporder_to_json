"""A staged, per-table router — the deck's architecture applied to the routing model itself.

The flat router is one network with ten sigmoid outputs, which is the neural equivalent of the
single-call strategy: one big question, every table competing for the same capacity, and the
rare tables losing. Held out on OO33 it reaches 28.8% recall against the hand-written rules' 73.1%.

The strategy comparison already answered this question once, for a different kind of model:
small questions beat one big question, specialists scale with the thing they specialise in, and
a gate should decide when to pay for the specialists. The same three ideas transfer.

    STAGE 1   deterministic, as the deck's sectioner is deterministic. The heading path is
              mapped to one of six coarse regions. This is far weaker than the rule table it
              sits beside: a region says *where in the order* a paragraph is, never which of the
              ten tables it feeds. Execution-unit covers Tasking, Grouping, AreaDefining and
              UnitData without separating them.

    STAGE 2   one small binary expert per table, each trained only on its own label, with its
              own class weight and its own threshold. A table with two positive examples is no
              longer sharing a hidden layer with one that has forty-two.

    GATE      a table with no training example at all is not predictable, at any capacity. The
              expert for it abstains and the rules answer for that table alone — which is the
              hybrid's gate: the primary method is authoritative, and the supplement is paid for
              only where it is needed.

The gate is the part that addresses the measured failure rather than the suspected one. Of the
52 table-assignments in OO33, 13 belong to Grouping and PrelimOpsInfo, which no other order in
the corpus contains a single example of, so a quarter of OO33 is unreachable by learning before
training starts.
"""
from __future__ import annotations

import re
from typing import Sequence

import numpy as np

from . import neural_router as NR

# ── stage 1: the coarse regions ───────────────────────────────
#
# Six classes, from the heading path alone. The point is to be much coarser than the rule table:
# "execution-unit" does not say whether a paragraph feeds Tasking or Grouping, which is the whole
# question the model is being asked.

REGIONS = ("situation", "mission", "execution-unit", "execution-general",
           "admin-command", "none")

_RX = (
    (re.compile(r"\bmission\b", re.I), "mission"),
    (re.compile(r"\bsituation\b", re.I), "situation"),
    (re.compile(r"\b(?:admin|logistic|sustainment|service support|command|signal|electronic)",
                re.I), "admin-command"),
    (re.compile(r"\bexecution\b", re.I), None),        # decided by what follows it
)
_GENERAL = re.compile(r"\b(?:general|concept|coordinat|co-ordinat)", re.I)


def region_of(path: str) -> str:
    """Which coarse part of the order a paragraph sits in."""
    p = path or ""
    for rx, name in _RX:
        if rx.search(p):
            if name:
                return name
            return "execution-general" if _GENERAL.search(p) else "execution-unit"
    return "none"


def region_onehot(rows: Sequence[dict]) -> np.ndarray:
    idx = {r: i for i, r in enumerate(REGIONS)}
    out = np.zeros((len(rows), len(REGIONS)), dtype=np.float32)
    for i, r in enumerate(rows):
        out[i, idx[region_of(r.get("path") or r.get("section") or "")]] = 1.0
    return out


def featurise_staged(rows: Sequence[dict]) -> np.ndarray:
    """The flat features, plus the stage-1 region as a one-hot block."""
    return np.hstack([NR.featurise(rows), region_onehot(rows)])


# ── stage 2: one expert per table ─────────────────────────────

class StagedRouter:
    """Ten per-table experts over staged features, with a rules gate for unlearnable tables."""

    def __init__(self, experts, table_names, thresholds, covered, meta=None):
        self.experts = experts              # one model per table, or None where uncovered
        self.tables = list(table_names)
        self.thresholds = thresholds
        self.covered = covered              # bool per table: had training examples
        self.meta = meta or {}

    def probabilities(self, rows: Sequence[dict]) -> np.ndarray:
        import torch
        x = torch.from_numpy(featurise_staged(rows))
        out = np.zeros((len(rows), len(self.tables)), dtype=np.float32)
        with torch.no_grad():
            for j, model in enumerate(self.experts):
                if model is None:
                    continue
                model.eval()
                out[:, j] = torch.sigmoid(model(x)).numpy().ravel()
        return out

    def predict(self, rows: Sequence[dict], rule_fallback: bool = True) -> np.ndarray:
        """A binary matrix. Where a table has no training evidence, the rules answer for it."""
        p = self.probabilities(rows)
        pred = (p >= self.thresholds).astype(np.float32)
        if rule_fallback:
            idx = {t: i for i, t in enumerate(self.tables)}
            for j, ok in enumerate(self.covered):
                if ok:
                    continue
                pred[:, j] = 0.0
                for i, r in enumerate(rows):
                    if self.tables[j] in (r.get("rule_route") or []):
                        pred[i, j] = 1.0
        return pred


def _fit_expert(x, y_col, *, epochs, seed, hidden, dropout, lr, wd, pos_cap):
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    model = nn.Sequential(nn.Linear(x.shape[1], hidden), nn.ReLU(), nn.Dropout(dropout),
                          nn.Linear(hidden, 1))
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=wd)
    pos = float(y_col.sum())
    w = float(np.clip((len(y_col) - pos) / max(pos, 1.0), 1.0, pos_cap))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor([w], dtype=torch.float32))
    xt = torch.from_numpy(x)
    yt = torch.from_numpy(y_col.reshape(-1, 1))
    batch = 32
    rng = np.random.default_rng(seed)
    for _ in range(epochs):
        model.train()
        order = rng.permutation(len(xt))
        for i in range(0, len(order), batch):
            sel = torch.from_numpy(order[i:i + batch])
            opt.zero_grad()
            loss_fn(model(xt[sel]), yt[sel]).backward()
            opt.step()
    model.eval()
    return model


def train(rows_tr: Sequence[dict], table_names: Sequence[str], *, epochs: int = 300, seed: int = 7,
          hidden: int = 32, dropout: float = 0.4, lr: float = 1e-3, wd: float = 1e-2,
          pos_cap: float = 80.0) -> StagedRouter:
    import torch

    x = featurise_staged(rows_tr)
    y = NR.labels_matrix(rows_tr, table_names)
    experts, thresholds, covered = [], np.full(len(table_names), 0.5, dtype=np.float32), []

    for j, _t in enumerate(table_names):
        col = y[:, j]
        if col.sum() == 0:
            experts.append(None)
            covered.append(False)
            thresholds[j] = 1.1          # never fires; the gate answers instead
            continue
        model = _fit_expert(x, col, epochs=epochs, seed=seed, hidden=hidden, dropout=dropout,
                            lr=lr, wd=wd, pos_cap=pos_cap)
        experts.append(model)
        covered.append(True)
        with torch.no_grad():
            p = torch.sigmoid(model(torch.from_numpy(x))).numpy().ravel()
        best, best_t = -1.0, 0.5
        for t in np.arange(0.05, 0.96, 0.05):
            f1 = NR.prf(col.reshape(-1, 1), (p >= t).astype(np.float32).reshape(-1, 1))["f1"]
            if f1 > best:
                best, best_t = f1, float(t)
        thresholds[j] = best_t

    return StagedRouter(experts, table_names, thresholds, covered,
                        {"epochs": epochs, "hidden": hidden, "dropout": dropout,
                         "trained_rows": len(rows_tr),
                         "uncovered": [t for t, c in zip(table_names, covered) if not c]})
