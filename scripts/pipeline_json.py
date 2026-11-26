#!/usr/bin/env python3
"""Emit the pipeline hierarchy as JSON, and print it as a tree.

    uv run python scripts/pipeline_json.py                    # all four, write + print
    uv run python scripts/pipeline_json.py grounded           # one of them
    uv run python scripts/pipeline_json.py --no-write         # print only

Writes assets/pipelines/opord_pipeline_v2.json. The structure comes from app/pipeline_spec.py,
which is the same declaration app/strategies.py executes, so the hierarchy below is the pipeline
that actually runs rather than a drawing of it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.pipeline_spec import STRATEGIES, step_counts   # noqa: E402
from app.schema_v2 import lexicon, tables               # noqa: E402

OUT = ROOT / "assets/pipelines/opord_pipeline_v2.json"

GLYPH = {"model": "◆", "deterministic": "▸", "gate": "◇", "artifact": "■"}
LEGEND = {"model": "a request to the language model",
          "deterministic": "ordinary code",
          "gate": "a decision that can stop work or reject a value",
          "artifact": "something produced and kept"}


def document() -> dict:
    lex = lexicon()
    return {
        "name": "OPORD -> ten-table record",
        "schema": "opord_db_v2",
        "description": "Four strategies for filling the ten DB-from-Op-Order tables from an "
                       "operation order. Declared in app/pipeline_spec.py and executed by "
                       "app/strategies.py, so this file is the pipeline, not a picture of it.",
        "step_kinds": LEGEND,
        "target": {
            "tables": [
                {"name": t,
                 "cardinality": lex["table_cardinality"][t],
                 "attributes": list(lex["field_types"][t]),
                 "coded_attributes": [f for f in lex["field_types"][t] if f in lex],
                 "time_attributes": [f for f, k in lex["field_types"][t].items() if k == "DTG"]}
                for t in tables()
            ],
            "attribute_count": sum(len(lex["field_types"][t]) for t in tables()),
        },
        "strategies": {
            name: {**{k: v for k, v in spec.items() if k != "stages"},
                   "step_counts": step_counts(name),
                   "stages": spec["stages"]}
            for name, spec in STRATEGIES.items()
        },
    }


def tree(name: str) -> str:
    spec = STRATEGIES[name]
    counts = step_counts(name)
    out = [f"\n{name}  —  {spec['title']}",
           f"  (v1: {spec['v1_name']} · model calls: {spec['model_calls']} · "
           + ", ".join(f"{n} {k}" for k, n in sorted(counts.items())) + ")"]
    for si, st in enumerate(spec["stages"]):
        last_stage = si == len(spec["stages"]) - 1
        out.append(f"  {'└─' if last_stage else '├─'} {st['title']}")
        pad = "     " if last_stage else "  │  "
        for i, step in enumerate(st["steps"]):
            branch = "└─" if i == len(st["steps"]) - 1 else "├─"
            count = f" ×{step['count']}" if "count" in step else ""
            out.append(f"{pad}{branch} {GLYPH[step['kind']]} {step['title']}{count}")
            inner = pad + ("   " if i == len(st["steps"]) - 1 else "│  ")
            if step.get("fn"):
                out.append(f"{inner}  {step['fn']}")
            if step.get("tables"):
                out.append(f"{inner}  -> {', '.join(step['tables'])}")
    return "\n".join(out)


def check_functions() -> list[str]:
    """Every function the spec names must exist.

    This is what makes "the declaration is the pipeline" a fact rather than a claim: a step that
    names code which has been renamed or deleted is caught here, not discovered by a reader of
    the JSON who trusts it.
    """
    import importlib

    bad = []
    for name, spec in STRATEGIES.items():
        for stage in spec["stages"]:
            for step in stage["steps"]:
                dotted = step.get("fn")
                if not dotted:
                    continue
                module, _, attr = dotted.rpartition(".")
                try:
                    obj = importlib.import_module(module)
                except ModuleNotFoundError:
                    # a method: app.pkg.mod.Class.method
                    head, _, cls = module.rpartition(".")
                    try:
                        obj = getattr(importlib.import_module(head), cls)
                    except (ModuleNotFoundError, AttributeError):
                        bad.append(f"{name}/{step['id']}: no module for {dotted}")
                        continue
                if not hasattr(obj, attr):
                    bad.append(f"{name}/{step['id']}: {dotted} does not exist")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("strategy", nargs="?", choices=sorted(STRATEGIES))
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()

    broken = check_functions()
    if broken:
        print("The declaration names code that does not exist:")
        for b in broken:
            print("  -", b)
        return 1

    names = [a.strategy] if a.strategy else list(STRATEGIES)
    print("  ".join(f"{g} {k}" for k, g in GLYPH.items()))
    for n in names:
        print(tree(n))

    if not a.no_write:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(document(), ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"\nwritten: {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
