"""A learned router: paragraph -> which of the ten tables it can fill.

`app.grounded.route` decides this with a table of section names. That table is exact on the
orders it was written against and silent on anything worded differently — it matches "Enemy" and
"Enemy Forces" because both were in front of me, and would miss "Enemy Situation". A learned
router is the obvious thing to compare it against: the input is a paragraph and where it sits,
the output is a set of tables, and every order the pipeline has processed has already recorded
both.

The network, smallest thing that can work on this much data:

    paragraph text  -> MiniLM (frozen, 384-d) ─┐
    heading path    -> MiniLM (frozen, 384-d) ─┼─> concat (776) -> Linear 776x128 -> ReLU
    7 structural scalars ──────────────────────┘                 -> Dropout(0.3)
                                                                 -> Linear 128x10 -> sigmoid

The sentence encoder is frozen and used only as a feature extractor: with a few hundred training
paragraphs, fine-tuning 22 million parameters would memorise the corpus and tell us nothing.
What is trained is 100k parameters on top of it, which is still far more than the data can
justify — hence dropout, weight decay, early stopping on a held-out *document*, and the
leave-one-document-out protocol in scripts/train_router.py. The honest claim this design can
support is "a learned router generalises across these documents about this well", not "this
model is good".

The encoder is `sentence-transformers/all-MiniLM-L6-v2`, already cached locally and already the
project's configured embedding model (app/config.py), so nothing is downloaded and nothing leaves
the machine.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Sequence

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "results" / "neural_router"
ENCODER_NAME = os.getenv("EMBED_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")

SCALARS = ("words", "position", "has_phase_prefix", "has_time", "names_units", "ends_colon",
           "is_label")

_encoder = None


def encoder():
    """The frozen sentence encoder, loaded once and kept offline."""
    global _encoder
    if _encoder is None:
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        from sentence_transformers import SentenceTransformer
        _encoder = SentenceTransformer(ENCODER_NAME, device="cpu")
    return _encoder


def embed(texts: Sequence[str]) -> np.ndarray:
    if not texts:
        return np.zeros((0, 384), dtype=np.float32)
    return np.asarray(encoder().encode(list(texts), batch_size=32, show_progress_bar=False,
                                       normalize_embeddings=True), dtype=np.float32)


def scalar_row(row: dict) -> list[float]:
    return [
        min(float(row.get("words") or 0) / 40.0, 2.0),
        float(row.get("position") or 0.0),
        1.0 if row.get("has_phase_prefix") else 0.0,
        1.0 if row.get("has_time") else 0.0,
        min(float(row.get("names_units") or 0) / 3.0, 2.0),
        1.0 if row.get("ends_colon") else 0.0,
        1.0 if (row.get("kind") == "label") else 0.0,
    ]


def featurise(rows: Sequence[dict]) -> np.ndarray:
    """(n, 775) — text embedding, path embedding, structural scalars."""
    text = embed([r.get("text", "") for r in rows])
    path = embed([r.get("path") or r.get("section") or "" for r in rows])
    extra = np.asarray([scalar_row(r) for r in rows], dtype=np.float32)
    return np.hstack([text, path, extra])


def labels_matrix(rows: Sequence[dict], table_names: Sequence[str]) -> np.ndarray:
    idx = {t: i for i, t in enumerate(table_names)}
    y = np.zeros((len(rows), len(table_names)), dtype=np.float32)
    for i, r in enumerate(rows):
        for t in r.get("labels") or []:
            if t in idx:
                y[i, idx[t]] = 1.0
    return y


# ── the network ───────────────────────────────────────────────

def build(in_dim: int, out_dim: int, hidden: int = 128, dropout: float = 0.3):
    import torch.nn as nn
    return nn.Sequential(
        nn.Linear(in_dim, hidden),
        nn.ReLU(),
        nn.Dropout(dropout),
        nn.Linear(hidden, out_dim),
    )


class Router:
    """A trained router, ready to predict. Thresholds are per table."""

    def __init__(self, model, table_names: list[str], thresholds: np.ndarray, meta: dict):
        self.model, self.tables, self.thresholds, self.meta = model, table_names, thresholds, meta

    def probabilities(self, rows: Sequence[dict]) -> np.ndarray:
        import torch
        self.model.eval()
        with torch.no_grad():
            x = torch.from_numpy(featurise(rows))
            return torch.sigmoid(self.model(x)).numpy()

    def predict(self, rows: Sequence[dict]) -> list[list[str]]:
        p = self.probabilities(rows)
        return [[t for j, t in enumerate(self.tables) if p[i, j] >= self.thresholds[j]]
                for i in range(len(rows))]

    def save(self, path: Path) -> None:
        import torch
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save({"state_dict": self.model.state_dict(), "tables": self.tables,
                    "thresholds": self.thresholds.tolist(), "meta": self.meta,
                    "in_dim": self.meta["in_dim"], "hidden": self.meta["hidden"]}, path)

    @classmethod
    def load(cls, path: Path) -> "Router":
        import torch
        blob = torch.load(path, map_location="cpu", weights_only=False)
        model = build(blob["in_dim"], len(blob["tables"]), blob["hidden"])
        model.load_state_dict(blob["state_dict"])
        model.eval()
        return cls(model, blob["tables"], np.asarray(blob["thresholds"], dtype=np.float32),
                   blob["meta"])


def default_path() -> Path:
    return MODEL_DIR / "router.pt"


def available() -> bool:
    return default_path().exists()


_cached: Router | None = None


def route_neural(block: dict, threshold_scale: float = 1.0) -> list[str]:
    """The learned router's answer for one paragraph, for use beside `app.grounded.route`."""
    global _cached
    if _cached is None:
        _cached = Router.load(default_path())
    p = _cached.probabilities([block])[0]
    th = _cached.thresholds * threshold_scale
    return [t for j, t in enumerate(_cached.tables) if p[j] >= th[j]]


# ── metrics ───────────────────────────────────────────────────

def prf(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    tp = float((y_true * y_pred).sum())
    fp = float(((1 - y_true) * y_pred).sum())
    fn = float((y_true * (1 - y_pred)).sum())
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    exact = float((y_true == y_pred).all(axis=1).mean()) if len(y_true) else 0.0
    return {"precision": round(100 * p, 1), "recall": round(100 * r, 1),
            "f1": round(100 * f1, 1), "exact_set": round(100 * exact, 1),
            "tp": int(tp), "fp": int(fp), "fn": int(fn)}


def read_dataset(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def route_for_group(group: dict, threshold_scale: float = 1.0) -> list[str]:
    """The learned router's answer for a group of sibling paragraphs.

    The model is trained per paragraph, and the pipeline routes a group, so the group's answer is
    the union over its paragraphs: a group feeds a table if any paragraph in it does. Taking the
    mean instead would let one data-bearing paragraph be outvoted by the placeholders around it,
    which is the wrong failure — a missed table loses data, a spurious one is caught downstream
    by the span check.
    """
    global _cached
    if _cached is None:
        _cached = Router.load(default_path())
    blocks = group.get("blocks") or [group]
    rows = []
    for b in blocks:
        rows.append({**b, "path": group.get("path") or b.get("path", ""),
                     "words": len(str(b.get("text", "")).split()),
                     "position": 0.5, "has_phase_prefix": False, "has_time": False,
                     "names_units": 0, "ends_colon": str(b.get("text", "")).rstrip().endswith(":")})
    probs = _cached.probabilities(rows).max(axis=0)
    th = _cached.thresholds * threshold_scale
    return [t for j, t in enumerate(_cached.tables) if probs[j] >= th[j]]
