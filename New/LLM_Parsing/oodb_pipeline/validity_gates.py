"""
Stage 7 — Six validity gates.

Per IMPLEMENTATION_PLAN.md: "auto checks; retry once with the error, else
flag (never silently delete)". Each gate returns a list of GateError; the
orchestrator (run_pipeline.py) retries generation once, feeding the gate
errors back into the prompt, and if a field is still wrong after retry, it
is flagged for human review rather than deleted or silently accepted.

The six gates, reworked for oodb_schema_v2.0.json's doctrine-matched,
UnitName/Phaseno-keyed flat-table shape:
  1. Schema conformance   — record validates against oodb_schema_v2.0.json
  2. Evidence traceability — every non-null leaf value traces to (a) an exact
                              phrase span, (b) a computed rule (DTG/unit/
                              int-code normalization), or (c) session context.
  3. DTG well-formedness   — every populated DTG-typed field (table-aware:
                              Grouping.DTG is String per doctrine, excluded)
                              matches the canonical pattern or a relative marker.
  4. Unit resolution       — every populated unit-typed field is a known unit
                              name, not an "UNRESOLVED: ..." value.
  5. Cross-table referential integrity — every Phaseno/PhNumer/PhNum
                              referenced from Tasking/Grouping/'Area Defining'/
                              UnitData/'Comd&Electr' must exist in 'Phase Info'
                              and not exceed MetaData.'No of Phases'; Grouping
                              FromDTG must not be after ToDTG when both are
                              canonical absolute DTGs.
  6. Codebook/int-code membership — Task/RelatedToPuropse/Duration values are
                              checked against the doctrine-confirmed codes in
                              schema/codebooks/*_codes.json (warning, not
                              error, for a code outside that list — the
                              codebooks are known-incomplete, so an unlisted
                              code is not necessarily wrong); 'Own/En' and
                              TimingType have zero confirmed codes at all, so
                              any non-null value there is flagged as a warning
                              on principle.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema.validators import validator_for

from .normalize import UNIT_FIELD_NAMES, INT_CODE_FIELD_NAMES, is_dtg_field

REPO_ROOT = Path(__file__).resolve().parent.parent.parent if (Path(__file__).resolve().parent.parent.parent / "schema").exists() else Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "schema" / "oodb_schema_v2.0.json"

_CANONICAL_DTG_RE = re.compile(r"^[0-9]{6}Z[A-Z]{3}[0-9]{2}$")
_RELATIVE_DTG_RES = [
    re.compile(r"^H[+-]\s*\d*$", re.IGNORECASE),
    re.compile(r"^D[+-]\s*\d*$", re.IGNORECASE),
    re.compile(r"^H[\s-]?HOUR$", re.IGNORECASE),
    re.compile(r"^D[\s-]?DAY$", re.IGNORECASE),
    re.compile(r"^ON\s+ORDER$", re.IGNORECASE),
]

# Tables (other than 'Phase Info' itself) that carry a phase-number reference,
# and which field holds it — spelling varies by table in the doctrine PDF.
PHASE_REF_FIELD_BY_TABLE = {
    "Tasking": "Phaseno",
    "Grouping": "Phaseno",
    "Area Defining": "Phaseno",
    "UnitData": "Phaseno",
    "Comd&Electr": "PhNum",  # typed String in the doctrine PDF, so may not always parse as int
}

# Fields with zero doctrine-confirmed codes at all (see schema/codebooks/
# own_en_codes.json, timing_type_codes.json) — any non-null value is
# unverifiable today, flagged as a warning rather than trusted or rejected.
UNVERIFIABLE_INT_FIELDS = {"Own/En", "TimingType"}

# (table, field_name) pairs that share a field name used as an int-code
# elsewhere but are doctrine-typed differently in this one table —
# OwnSitInfo.Task is String, unlike every other "Task" field (Int).
NON_INT_CODE_EXCEPTIONS = {("OwnSitInfo", "Task")}


@dataclass
class GateError:
    gate: int
    gate_name: str
    field_path: str
    message: str
    severity: str = "error"  # "error" (retry/flag) or "warning" (record but don't block)


def _walk_leaves(node: Any, path: str = "$"):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _walk_leaves(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _walk_leaves(item, f"{path}[{i}]")
    else:
        yield path, node


def _table_of(path: str) -> str | None:
    """Extracts the top-level table name from a '$.<table>...' path, e.g.
    '$.Tasking[0].UnitName' -> 'Tasking', '$.MetaData.UnitName' -> 'MetaData'."""
    if not path.startswith("$."):
        return None
    rest = path[2:]
    m = re.match(r"^([^.\[]+)", rest)
    return m.group(1) if m else None


def gate1_schema_conformance(record: dict) -> list[GateError]:
    schema = json.loads(SCHEMA_PATH.read_text())
    cls = validator_for(schema)
    validator = cls(schema)
    errors = []
    for err in validator.iter_errors(record):
        errors.append(GateError(1, "schema_conformance", "$" + "".join(f".{p}" if isinstance(p, str) else f"[{p}]" for p in err.absolute_path), err.message))
    return errors


def gate2_evidence_traceability(record: dict, provenance: dict[str, dict]) -> list[GateError]:
    """
    provenance: field_path -> {"source": "span"|"rule"|"context", "sourceNode": str|None}
    A leaf value with no provenance entry (and no rule/context justification) is
    flagged, never auto-deleted — the human reviewer makes the final call.
    """
    errors = []
    for path, value in _walk_leaves(record):
        if value is None or value == [] or path.endswith(".schemaVersion"):
            continue
        prov = provenance.get(path)
        if prov is None:
            errors.append(GateError(2, "evidence_traceability", path, f"value {value!r} has no provenance record (no span/rule/context)"))
        elif prov.get("source") not in {"span", "rule", "context"}:
            errors.append(GateError(2, "evidence_traceability", path, f"value {value!r} has unrecognized provenance source {prov.get('source')!r}"))
    return errors


def gate3_dtg_wellformed(record: dict) -> list[GateError]:
    errors = []
    for path, value in _walk_leaves(record):
        field_name = path.rsplit(".", 1)[-1].split("[")[0]
        table = _table_of(path)
        if value is None or not table or not is_dtg_field(table, field_name):
            continue
        if _CANONICAL_DTG_RE.match(value):
            continue
        if any(p.match(value) for p in _RELATIVE_DTG_RES):
            continue
        errors.append(GateError(3, "dtg_wellformed", path, f"'{value}' is neither a canonical DTG nor a recognized relative marker"))
    return errors


def gate4_unit_resolution(record: dict) -> list[GateError]:
    errors = []
    for path, value in _walk_leaves(record):
        field_name = path.rsplit(".", 1)[-1].split("[")[0]
        if field_name not in UNIT_FIELD_NAMES or value is None:
            continue
        if isinstance(value, str) and value.startswith("UNRESOLVED:"):
            errors.append(GateError(4, "unit_resolution", path, f"unit not resolved against orbat_registry.json: {value}"))
    return errors


def gate5_cross_table_referential_integrity(record: dict) -> list[GateError]:
    errors = []

    phase_info_rows = record.get("Phase Info") or []
    known_phase_numbers = {r.get("PhNumer") for r in phase_info_rows if isinstance(r.get("PhNumer"), int)}
    no_of_phases = (record.get("MetaData") or {}).get("No of Phases")

    for table, field in PHASE_REF_FIELD_BY_TABLE.items():
        for i, row in enumerate(record.get(table) or []):
            raw = row.get(field)
            if raw is None:
                continue
            phaseno = raw if isinstance(raw, int) else (int(raw) if isinstance(raw, str) and raw.isdigit() else None)
            if phaseno is None:
                continue  # e.g. Comd&Electr.PhNum genuinely isn't numeric this time — not this gate's concern
            path = f"$.{table}[{i}].{field}"
            if known_phase_numbers and phaseno not in known_phase_numbers:
                errors.append(GateError(5, "cross_table_referential_integrity", path, f"{field}={phaseno} does not match any 'Phase Info' row's PhNumer {sorted(known_phase_numbers)}"))
            if isinstance(no_of_phases, int) and phaseno > no_of_phases:
                errors.append(GateError(5, "cross_table_referential_integrity", path, f"{field}={phaseno} exceeds MetaData.'No of Phases'={no_of_phases}"))

    for i, row in enumerate(record.get("Grouping") or []):
        start, end = row.get("FromDTG"), row.get("ToDTG")
        if start and end and _CANONICAL_DTG_RE.match(start) and _CANONICAL_DTG_RE.match(end) and start > end:
            errors.append(GateError(5, "cross_table_referential_integrity", f"$.Grouping[{i}]", f"FromDTG {start} is after ToDTG {end}"))

    return errors


def gate6_codebook_membership(record: dict) -> list[GateError]:
    errors = []
    for path, value in _walk_leaves(record):
        if value is None:
            continue
        field_name = path.rsplit(".", 1)[-1].split("[")[0]

        if (_table_of(path), field_name) in NON_INT_CODE_EXCEPTIONS:
            continue  # e.g. OwnSitInfo.Task is doctrine-typed String, unlike every other "Task" field

        if field_name in UNVERIFIABLE_INT_FIELDS:
            errors.append(GateError(6, "codebook_membership", path, f"'{field_name}' has zero doctrine-confirmed codes yet — value {value!r} cannot be verified", severity="warning"))
            continue

        known_codes = INT_CODE_FIELD_NAMES.get(field_name)
        if known_codes is not None and str(value) not in known_codes:
            errors.append(GateError(6, "codebook_membership", path, f"code {value!r} for '{field_name}' is not in the doctrine-confirmed list {known_codes} (may still be valid — codebook is known-incomplete)", severity="warning"))

    return errors


def run_all_gates(record: dict, provenance: dict[str, dict] | None = None) -> list[GateError]:
    provenance = provenance or {}
    errors: list[GateError] = []
    errors += gate1_schema_conformance(record)
    errors += gate2_evidence_traceability(record, provenance)
    errors += gate3_dtg_wellformed(record)
    errors += gate4_unit_resolution(record)
    errors += gate5_cross_table_referential_integrity(record)
    errors += gate6_codebook_membership(record)
    return errors


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("record_path", type=Path)
    ap.add_argument("--provenance", type=Path, default=None)
    args = ap.parse_args()
    record = json.loads(args.record_path.read_text())
    provenance = json.loads(args.provenance.read_text()) if args.provenance else {}
    for e in run_all_gates(record, provenance):
        print(f"[gate {e.gate}:{e.gate_name}] ({e.severity}) {e.field_path}: {e.message}")
