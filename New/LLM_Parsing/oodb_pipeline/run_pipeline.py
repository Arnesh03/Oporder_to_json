"""
Orchestrator: Ingest -> Segment -> Entity pass -> Constrained generation
(per table) -> Normalize -> Six validity gates (retry once, else flag) -> Export.

Writes three files per order, keeping provenance separate from the fixed
OODB export as required by IMPLEMENTATION_PLAN.md section 2:
  <order_id>.export.json      the fixed OODB JSON (exact schema keys only)
  <order_id>.provenance.json  field_path -> {source, sourceNode} evidence map
  <order_id>.flags.json       gate errors that survived the one retry, for
                               review_ui's risk-sorted human review queue
                               (never silently dropped)
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from .entity_pass import EntityRegistry, annotate
from .generate import DEFAULT_MODEL, TABLE_NAMES, call_model, evidence_check
from .ingest import ingest
from .normalize import Normalizer
from .segment import segment
from .validity_gates import GateError, run_all_gates

REPO_ROOT = Path(__file__).resolve().parent.parent.parent if (Path(__file__).resolve().parent.parent.parent / "schema").exists() else Path(__file__).resolve().parent.parent


def _errors_for_table(errors: list[GateError], table: str) -> list[GateError]:
    return [e for e in errors if e.field_path.startswith(f"$.{table}") or e.field_path.startswith(f"$.{table}[")]


def _retry_note(errors: list[GateError]) -> str:
    return "\n".join(f"- {e.field_path}: {e.message}" for e in errors)


def run(
    input_path: str | Path,
    model: str = DEFAULT_MODEL,
    max_retries: int = 1,
    progress_callback: Callable[[str, str], None] | None = None,
) -> tuple[dict, dict, list[GateError]]:
    """progress_callback(table_name, phase), phase in {"start", "done", "retry"} —
    purely cosmetic (e.g. review_ui shows a live per-table status list), never
    changes what gets generated."""
    def notify(table: str, phase: str) -> None:
        if progress_callback:
            progress_callback(table, phase)

    registry = EntityRegistry()
    normalizer = Normalizer(registry)

    ingest_result = ingest(input_path)
    nodes = segment(ingest_result.raw_text)
    annotated = annotate(nodes, registry)

    record: dict = {"schemaVersion": "2.0"}
    provenance: dict[str, dict] = {}
    raw_values: dict[str, Any] = {}
    table_nodes_by_table: dict[str, list] = {}

    for table in TABLE_NAMES:
        notify(table, "start")
        table_nodes = [a for a in annotated if table in a.node.tables]
        table_nodes_by_table[table] = table_nodes
        raw_value = call_model(table, table_nodes, model=model)
        raw_values[table] = raw_value
        prov_frag = evidence_check(table, raw_value, table_nodes, normalizer)
        provenance.update(prov_frag)
        normalized_value, warnings = normalizer.normalize_table_value(table, raw_value)
        record[table] = normalized_value
        notify(table, "done")

    errors = run_all_gates(record, provenance)

    for attempt in range(max_retries):
        blocking = [e for e in errors if e.severity == "error"]
        if not blocking:
            break
        tables_to_retry = {t for t in TABLE_NAMES for e in blocking if e.field_path.startswith(f"$.{t}")}
        for table in tables_to_retry:
            table_errors = _errors_for_table(blocking, table)
            if not table_errors:
                continue
            notify(table, "retry")
            table_nodes = table_nodes_by_table[table]
            raw_value = call_model(table, table_nodes, model=model, retry_note=_retry_note(table_errors))
            raw_values[table] = raw_value
            prov_frag = evidence_check(table, raw_value, table_nodes, normalizer)
            for k in list(provenance.keys()):
                if k.startswith(f"$.{table}"):
                    del provenance[k]
            provenance.update(prov_frag)
            normalized_value, warnings = normalizer.normalize_table_value(table, raw_value)
            record[table] = normalized_value
            notify(table, "done")
        errors = run_all_gates(record, provenance)

    return record, provenance, errors


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_path")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--out-dir", type=Path, default=REPO_ROOT / "data" / "gold_store" / "pipeline_output")
    ap.add_argument("--max-retries", type=int, default=1)
    args = ap.parse_args()

    order_id = Path(args.input_path).stem
    record, provenance, errors = run(args.input_path, model=args.model, max_retries=args.max_retries)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / f"{order_id}.export.json").write_text(json.dumps(record, indent=2))
    (args.out_dir / f"{order_id}.provenance.json").write_text(json.dumps(provenance, indent=2))
    (args.out_dir / f"{order_id}.flags.json").write_text(
        json.dumps([asdict(e) for e in errors], indent=2)
    )

    blocking = [e for e in errors if e.severity == "error"]
    print(f"{order_id}: exported with {len(blocking)} unresolved error-severity flags, {len(errors) - len(blocking)} warnings")
    for e in errors[:20]:
        print(f"  [gate {e.gate}:{e.gate_name}] ({e.severity}) {e.field_path}: {e.message}")


if __name__ == "__main__":
    main()
