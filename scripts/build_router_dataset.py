#!/usr/bin/env python3
"""Build the training set for the neural router: paragraph -> the tables it feeds.

    uv run python scripts/build_router_dataset.py --mappings results/grounded

Routing is the one decision in the pipeline that is currently a hand-written table of section
names (`app.grounded.route`). It is also the decision that fails first on an order whose headings
are worded differently, because the table can only match what it was written to match. So it is
the natural place to put a learned model: the input is a paragraph and where it sits, the output
is which of the ten tables it can fill, and both are already recorded for every order processed.

Where the labels come from, and how much each is worth:

  OO33_unprotected   from assets/examples/OO33_unprotected/OO33_unprotected.provenance.json —
                     hand-marked citations, checked by scripts/build_oo33_gold.py, which refuses
                     to write the gold unless every quoted value is in the paragraph it cites.
                     These are gold labels.

  the five others    from the mapping a verified run produced. Every cell in those mappings
                     passed the span check, so a label is never attached to a paragraph that does
                     not contain the value — but the set of labels is this pipeline's opinion,
                     not a human's. Training on them is distillation, and a model that learns
                     them perfectly has learned to imitate the rules, not to beat them.

That distinction is recorded per row as `label_source`, so the training script can weight, hold
out or report on them separately rather than silently mixing gold with self-produced labels.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import dtg as dtg_grammar                   # noqa: E402
from app.doc_blocks import segment                   # noqa: E402
from app.grounded import DERIVED_TABLES, route, routable_tables, units_in             # noqa: E402
from app.doc_blocks import groups as group_blocks    # noqa: E402
from app.schema_v2 import tables                     # noqa: E402

EXAMPLES = ROOT / "assets/examples"
OUT = ROOT / "assets/eval/router_dataset.jsonl"
_PHASE = re.compile(r"^\s*phase\s*[-–]?\s*\d+\s*[.:)]", re.I)


def rel(p: Path) -> str:
    """A path shown relative to the project where it is inside it, and in full where it is not."""
    try:
        return str(Path(p).relative_to(ROOT))
    except ValueError:
        return str(p)


def labels_from_provenance(doc: str) -> dict[str, set[str]] | None:
    path = EXAMPLES / doc / f"{doc}.provenance.json"
    if not path.exists():
        return None
    prov = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for table, rows in (prov.get("rows") or {}).items():
        entries = [rows] if isinstance(rows, dict) else rows
        for entry in entries:
            for bid in entry.get("cited") or []:
                out.setdefault(bid, set()).add(table)
    return out


def labels_from_mapping(path: Path) -> dict[str, set[str]]:
    mapping = json.loads(path.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for cell in mapping.get("cells") or []:
        if cell.get("block"):
            out.setdefault(cell["block"], set()).add(cell["table"])
    return out


def features(block: dict, index: int, total: int, group_path: str) -> dict:
    """What the model sees besides the text. Structure the rules use, made explicit so the model
    can learn to use it too — or learn to ignore it."""
    text = block["text"]
    return {
        "kind": block["kind"],
        "section": block["section"],
        "subsection": block["subsection"],
        "label": block["label"],
        "path": group_path or block["path"],
        "words": len(text.split()),
        "position": round(index / max(total - 1, 1), 4),
        "has_phase_prefix": bool(_PHASE.match(text)),
        "has_time": bool(dtg_grammar.first(text)),
        "names_units": len(units_in(text)),
        "ends_colon": text.rstrip().endswith(":"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mappings", default=".grounded_out",
                    help="directory holding <doc>.mapping.json for the non-OO33 orders")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    maps = Path(a.mappings)
    rows: list[dict] = []
    counts: dict[str, int] = {}

    for doc_dir in sorted(p for p in EXAMPLES.iterdir() if p.is_dir()):
        doc = doc_dir.name
        src = doc_dir / f"{doc}.docx"
        if not src.exists():
            src = doc_dir / f"{doc}.txt"
        if not src.exists():
            continue

        gold = labels_from_provenance(doc)
        source = "hand-marked"
        if gold is None:
            m = maps / f"{doc}.mapping.json"
            if not m.exists():
                print(f"  skip {doc}: no provenance file and no mapping in {maps}")
                continue
            gold, source = labels_from_mapping(m), "pipeline"

        blocks = segment(str(src))
        path_of = {b["id"]: g["path"] for g in group_blocks(blocks) for b in g["blocks"]}
        # How the order marks its outline. OO33 uses Word heading styles and writes its sections
        # in capitals; the five-paragraph orders number theirs ("1. Situation"). The two are
        # different enough that a model trained on one has not seen the other.
        caps = sum(1 for b in blocks if b["section"] and b["section"].isupper())
        doc_format = "word-outline" if caps else "numbered"
        for i, b in enumerate(blocks):
            if b["kind"] in ("section", "subsection"):
                continue                       # a heading is scope, not a paragraph to route
            cited = sorted(gold.get(b["id"], set()))
            # `labels` is the routing task: the tables a routing decision gates. `cited_tables`
            # keeps the full record of what the paragraph fed, including the derived tables, so
            # nothing is lost — it is simply not scored as a routing decision.
            y = [t for t in cited if t not in DERIVED_TABLES]
            rule = sorted(set(route({**b, "path": path_of.get(b["id"], b["path"])})))
            rows.append({
                "doc": doc, "block": b["id"], "text": b["text"],
                "labels": y, "cited_tables": cited,
                "label_source": source, "doc_format": doc_format,
                "rule_route": [t for t in rule if t not in DERIVED_TABLES],
                "rule_route_all": rule,
                **features(b, i, len(blocks), path_of.get(b["id"], "")),
            })
        counts[doc] = sum(1 for r in rows if r["doc"] == doc)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    labelled = sum(1 for r in rows if r["labels"])
    print(f"\n{len(rows)} paragraphs from {len(counts)} order(s) -> {rel(out)}")
    for doc, n in counts.items():
        src = next(r["label_source"] for r in rows if r["doc"] == doc)
        fmt = next(r["doc_format"] for r in rows if r["doc"] == doc)
        pos = sum(1 for r in rows if r["doc"] == doc and r["labels"])
        print(f"  {doc:<22} {n:>4} paragraphs, {pos:>3} feed a table   "
              f"labels: {src:<12} format: {fmt}")
    print(f"\n{labelled} of {len(rows)} paragraphs feed at least one table "
          f"({100 * labelled / max(len(rows), 1):.0f}%).")
    per_table = {t: sum(1 for r in rows if t in r["labels"]) for t in routable_tables()}
    print("per table (routable): " + ", ".join(f"{t} {n}" for t, n in per_table.items() if n))
    derived = {t: sum(1 for r in rows if t in r["cited_tables"]) for t in DERIVED_TABLES}
    print("excluded as derived, not routed: "
          + ", ".join(f"{t} {n}" for t, n in derived.items())
          + "  (filled by _area_defining/_unit_data over the finished record, "
            "whatever the router says)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
