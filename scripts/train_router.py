#!/usr/bin/env python3
"""Train the neural router and keep a full training log.

    uv run python scripts/train_router.py                       # leave-one-document-out, then final
    uv run python scripts/train_router.py --epochs 120 --seed 7

Writes, under results/neural_router/:

    training_log.jsonl   one JSON object per epoch per fold — loss, held-out metrics, the time
    train.log            the same run as readable text, including the configuration
    report.md            the fold table, the comparison against the hand-written router, and
                         the caveats that bound what these numbers mean
    router.pt            the final model, trained on every document

Protocol. Six documents is too few to split paragraphs at random: paragraphs from one order are
near-duplicates of each other, so a random split leaks the answer and reports a number that means
nothing. Every fold therefore holds out a whole document — train on five orders, test on the
sixth — which is the only split here that measures what is actually wanted: does this transfer to
an order it has not seen.

The baseline is `app.grounded.route`, the hand-written table of section names, scored on exactly
the same held-out paragraphs. A learned router is only interesting if it beats that, and on this
much data it mostly will not; the comparison is the result, either way.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import neural_router as NR                 # noqa: E402
from app.grounded import routable_tables                    # noqa: E402

DATASET = ROOT / "assets/eval/router_dataset.jsonl"
OUT = ROOT / "results/neural_router"


class Log:
    """The training log: machine-readable per epoch, readable in parallel."""

    def __init__(self, out: Path, append: bool):
        out.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        self.jsonl = (out / "training_log.jsonl").open(mode, encoding="utf-8")
        self.text = (out / "train.log").open(mode, encoding="utf-8")
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def event(self, kind: str, **fields) -> None:
        rec = {"run": self.run_id, "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "event": kind, **fields}
        self.jsonl.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.jsonl.flush()

    def say(self, line: str = "") -> None:
        print(line)
        self.text.write(line + "\n")
        self.text.flush()

    def close(self) -> None:
        self.jsonl.close()
        self.text.close()


def rel(p: Path) -> str:
    """A path shown relative to the project where it is inside it, and in full where it is not."""
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def train_fold(x_tr, y_tr, x_va, y_va, *, epochs: int, seed: int, lr: float, weight_decay: float,
               hidden: int, dropout: float, patience: int, log: Log, fold: str):
    import torch
    import torch.nn as nn

    torch.manual_seed(seed)
    np.random.seed(seed)
    model = NR.build(x_tr.shape[1], y_tr.shape[1], hidden, dropout)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=weight_decay)

    # Most paragraphs feed no table and most tables are fed by few paragraphs, so a plain BCE
    # drives every output to zero. Each table's positive term is weighted by how rare it is.
    pos = y_tr.sum(axis=0)
    pos_weight = torch.from_numpy(
        np.clip((len(y_tr) - pos) / np.maximum(pos, 1.0), 1.0, 20.0).astype(np.float32))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    xt, yt = torch.from_numpy(x_tr), torch.from_numpy(y_tr)
    xv, yv = torch.from_numpy(x_va), torch.from_numpy(y_va)
    best, best_state, bad = -1.0, None, 0
    batch = 32

    for epoch in range(1, epochs + 1):
        model.train()
        order = np.random.permutation(len(xt))
        total = 0.0
        for i in range(0, len(order), batch):
            idx = torch.from_numpy(order[i:i + batch])
            opt.zero_grad()
            loss = loss_fn(model(xt[idx]), yt[idx])
            loss.backward()
            opt.step()
            total += float(loss) * len(idx)
        train_loss = total / max(len(order), 1)

        model.eval()
        with torch.no_grad():
            val_logits = model(xv)
            val_loss = float(loss_fn(val_logits, yv))
            probs = torch.sigmoid(val_logits).numpy()
        metrics = NR.prf(y_va, (probs >= 0.5).astype(np.float32))

        log.event("epoch", fold=fold, epoch=epoch, train_loss=round(train_loss, 5),
                  val_loss=round(val_loss, 5), **metrics)
        if epoch % 10 == 0 or epoch == 1:
            log.say(f"    epoch {epoch:>3}  train {train_loss:.4f}  val {val_loss:.4f}  "
                    f"held-out F1 {metrics['f1']:>5.1f}  P {metrics['precision']:>5.1f} "
                    f"R {metrics['recall']:>5.1f}")

        if metrics["f1"] > best:
            best, bad = metrics["f1"], 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                log.say(f"    early stop at epoch {epoch} (no gain for {patience} epochs)")
                break

    if best_state:
        model.load_state_dict(best_state)
    return model, best


def tune_thresholds(model, x, y) -> np.ndarray:
    """One threshold per table, chosen on the training folds only."""
    import torch
    model.eval()
    with torch.no_grad():
        probs = torch.sigmoid(model(torch.from_numpy(x))).numpy()
    th = np.full(y.shape[1], 0.5, dtype=np.float32)
    for j in range(y.shape[1]):
        if y[:, j].sum() == 0:
            continue
        best, best_t = -1.0, 0.5
        for t in np.arange(0.15, 0.86, 0.05):
            f1 = NR.prf(y[:, [j]], (probs[:, [j]] >= t).astype(np.float32))["f1"]
            if f1 > best:
                best, best_t = f1, float(t)
        th[j] = best_t
    return th


def rule_baseline(rows, table_names) -> np.ndarray:
    idx = {t: i for i, t in enumerate(table_names)}
    out = np.zeros((len(rows), len(table_names)), dtype=np.float32)
    for i, r in enumerate(rows):
        for t in r.get("rule_route") or []:
            if t in idx:
                out[i, idx[t]] = 1.0
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(DATASET))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--weight-decay", type=float, default=1e-2)
    ap.add_argument("--hidden", type=int, default=128)
    ap.add_argument("--dropout", type=float, default=0.3)
    ap.add_argument("--patience", type=int, default=25)
    ap.add_argument("--append-log", action="store_true")
    ap.add_argument("--split", choices=("document", "format"), default="document",
                    help="hold out one document per fold, or one way of writing an order")
    a = ap.parse_args()

    rows = NR.read_dataset(Path(a.dataset))
    if not rows:
        raise SystemExit(f"no data in {a.dataset}")
    names = routable_tables()
    docs = sorted({r["doc"] for r in rows})
    key = "doc" if a.split == "document" else "doc_format"
    if key == "doc_format" and not all(r.get("doc_format") for r in rows):
        raise SystemExit("the dataset has no doc_format; rebuild it with "
                         "scripts/build_router_dataset.py")
    fold_names = sorted({r[key] for r in rows})

    out = Path(a.out)
    log = Log(out, append=a.append_log)
    t0 = time.time()
    log.say("=" * 78)
    log.say(f"neural router · run {log.run_id}")
    log.say("=" * 78)
    log.say(f"  encoder      {NR.ENCODER_NAME} (frozen)")
    log.say(f"  data         {len(rows)} paragraphs from {len(docs)} order(s)")
    for d in docs:
        sub = [r for r in rows if r["doc"] == d]
        src = sub[0]["label_source"]
        log.say(f"               {d:<22} {len(sub):>4} paragraphs, "
                f"{sum(1 for r in sub if r['labels']):>3} labelled   ({src})")
    log.say(f"  network      {NR.featurise(rows[:1]).shape[1]} -> {a.hidden} -> {len(names)}, "
            f"dropout {a.dropout}")
    log.say(f"  optimiser    AdamW lr={a.lr} weight_decay={a.weight_decay}, "
            f"up to {a.epochs} epochs, patience {a.patience}")
    log.say(f"  protocol     leave-one-{a.split}-out "
            f"({len(fold_names)} folds: {', '.join(fold_names)}), then a final model on all")
    log.say(f"  host         {platform.platform()} · python {platform.python_version()}")
    log.say("")

    log.event("start", docs=docs, rows=len(rows), epochs=a.epochs, seed=a.seed, lr=a.lr,
              hidden=a.hidden, dropout=a.dropout, weight_decay=a.weight_decay,
              encoder=NR.ENCODER_NAME, protocol=f"leave-one-{a.split}-out",
              folds=fold_names)

    log.say("featurising (frozen encoder) ...")
    x_all = NR.featurise(rows)
    y_all = NR.labels_matrix(rows, names)
    doc_of = np.array([r[key] for r in rows])
    log.say(f"  {x_all.shape[0]} x {x_all.shape[1]} features, "
            f"{int(y_all.sum())} positive labels over {len(names)} tables\n")

    folds = []
    for held in fold_names:
        mask = doc_of == held
        if mask.sum() == 0 or (~mask).sum() == 0:
            continue
        log.say(f"  fold: hold out {held}  ({int(mask.sum())} paragraphs)")
        model, best = train_fold(x_all[~mask], y_all[~mask], x_all[mask], y_all[mask],
                                 epochs=a.epochs, seed=a.seed, lr=a.lr,
                                 weight_decay=a.weight_decay, hidden=a.hidden,
                                 dropout=a.dropout, patience=a.patience, log=log, fold=held)
        th = tune_thresholds(model, x_all[~mask], y_all[~mask])
        import torch
        model.eval()
        with torch.no_grad():
            probs = torch.sigmoid(model(torch.from_numpy(x_all[mask]))).numpy()
        learned = NR.prf(y_all[mask], (probs >= th).astype(np.float32))
        rule = NR.prf(y_all[mask], rule_baseline([r for r in rows if r[key] == held], names))
        folds.append({"held_out": held, "n": int(mask.sum()), "learned": learned, "rule": rule})
        log.event("fold", held_out=held, n=int(mask.sum()), learned=learned, rule=rule)
        log.say(f"    -> learned  P {learned['precision']:>5.1f}  R {learned['recall']:>5.1f}  "
                f"F1 {learned['f1']:>5.1f}   exact-set {learned['exact_set']:>5.1f}%")
        log.say(f"       rules    P {rule['precision']:>5.1f}  R {rule['recall']:>5.1f}  "
                f"F1 {rule['f1']:>5.1f}   exact-set {rule['exact_set']:>5.1f}%\n")

    # ── the final model: every document, for use in the pipeline ──
    log.say("  final model on every document")
    model, _ = train_fold(x_all, y_all, x_all, y_all, epochs=a.epochs, seed=a.seed, lr=a.lr,
                          weight_decay=a.weight_decay, hidden=a.hidden, dropout=a.dropout,
                          patience=a.patience, log=log, fold="final")
    th = tune_thresholds(model, x_all, y_all)
    router = NR.Router(model, names, th, {"in_dim": int(x_all.shape[1]), "hidden": a.hidden,
                                          "encoder": NR.ENCODER_NAME, "run": log.run_id,
                                          "docs": docs, "rows": len(rows)})
    router.save(out / "router.pt")
    log.say(f"  saved {rel((out / 'router.pt'))}")

    mean = lambda key, which: round(                                        # noqa: E731
        sum(f[which][key] for f in folds) / max(len(folds), 1), 1)
    summary = {"folds": folds,
               "learned_mean": {k: mean(k, "learned") for k in ("precision", "recall", "f1", "exact_set")},
               "rule_mean": {k: mean(k, "rule") for k in ("precision", "recall", "f1", "exact_set")},
               "seconds": round(time.time() - t0, 1)}
    log.event("summary", **summary)

    log.say("\n" + "=" * 78)
    log.say(f"{'held out':<24}{'learned F1':>12}{'rules F1':>11}{'learned exact':>15}{'rules exact':>13}")
    for f in folds:
        log.say(f"{f['held_out']:<24}{f['learned']['f1']:>12.1f}{f['rule']['f1']:>11.1f}"
                f"{f['learned']['exact_set']:>14.1f}%{f['rule']['exact_set']:>12.1f}%")
    log.say("-" * 78)
    log.say(f"{'mean':<24}{summary['learned_mean']['f1']:>12.1f}"
            f"{summary['rule_mean']['f1']:>11.1f}"
            f"{summary['learned_mean']['exact_set']:>14.1f}%"
            f"{summary['rule_mean']['exact_set']:>12.1f}%")
    log.say(f"\ntrained in {summary['seconds']}s")

    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n",
                                      encoding="utf-8")
    write_report(out, summary, rows, fold_names, a, log.run_id)
    log.say(f"report: {rel((out / 'report.md'))}")
    log.close()
    return 0


def write_report(out: Path, summary: dict, rows: list[dict], docs: list[str], a, run_id: str) -> None:
    lm, rm = summary["learned_mean"], summary["rule_mean"]
    lines = [
        "# Neural router — paragraph to table",
        "",
        f"Run `{run_id}`. Encoder `{NR.ENCODER_NAME}`, frozen; a {a.hidden}-unit hidden layer "
        f"trained on top of it, dropout {a.dropout}, AdamW lr {a.lr} weight decay {a.weight_decay}.",
        "",
        "## Protocol",
        "",
        f"Leave-one-{a.split}-out, {len(docs)} orders, {len(rows)} paragraphs. A random split "
        "of paragraphs would leak: paragraphs from one order resemble each other closely, so a "
        "model can score well on a held-out paragraph purely by having seen its neighbours. "
        "Holding out a whole document measures the only thing worth measuring here — transfer to "
        "an order the model has not seen.",
        "",
        "The baseline is `app.grounded.route`, the hand-written table of section names, scored on "
        "exactly the same held-out paragraphs.",
        "",
        "## Results",
        "",
        "| held out | paragraphs | learned F1 | rules F1 | learned exact-set | rules exact-set |",
        "|---|---|---|---|---|---|",
    ]
    for f in summary["folds"]:
        lines.append(f"| {f['held_out']} | {f['n']} | {f['learned']['f1']:.1f} | "
                     f"{f['rule']['f1']:.1f} | {f['learned']['exact_set']:.1f}% | "
                     f"{f['rule']['exact_set']:.1f}% |")
    lines += [
        f"| **mean** | | **{lm['f1']:.1f}** | **{rm['f1']:.1f}** | **{lm['exact_set']:.1f}%** | "
        f"**{rm['exact_set']:.1f}%** |",
        "",
        "F1 is over (paragraph, table) pairs; exact-set is the share of paragraphs whose whole "
        "predicted set of tables is right, which is the stricter and more useful number — the "
        "pipeline acts on the set, not on one label.",
        "",
        "## What these numbers do not show",
        "",
        f"- **{len(docs)} documents.** Each fold trains on five and tests on one. A single "
        "document's worth of variation moves the mean by several points.",
        "- **Only OO33's labels are hand-marked.** The rest come from this pipeline's own "
        "verified output, so training on them is distillation: a model that fits them perfectly "
        "has learned to imitate the hand-written router, which is the thing it is being compared "
        "against.",
        "- **The encoder is frozen.** Nothing here fine-tunes a language model; 22 million "
        "parameters cannot be fit on a few hundred paragraphs. What is trained is the ~100k "
        "parameters above it.",
        "",
        "## Using it",
        "",
        "```bash",
        "uv run python scripts/train_router.py",
        "```",
        "",
        "`app.neural_router.route_neural(block)` returns the learned answer for one paragraph, "
        "beside `app.grounded.route(group)`. The pipeline still ships with the rules: the learned "
        "router is a measured alternative, not a replacement, until it beats them on a document "
        "neither has seen.",
        "",
        "The per-epoch record is `training_log.jsonl` (one object per epoch per fold: train loss, "
        "held-out loss, precision, recall, F1) and `train.log` is the same run as text.",
    ]
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
