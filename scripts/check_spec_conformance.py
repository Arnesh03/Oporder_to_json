#!/usr/bin/env python3
"""Check the schema, the gold files and any prediction against the specification verbatim.

SPEC below is transcribed directly from "DB from Op Order" (Json_1_OODB.pdf), attribute by
attribute, in the order the document lists them. Everything else in the project is checked
against this and nothing else, so a drift anywhere shows up as a diff rather than an opinion.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# (table, cardinality, [(attribute as the spec writes it, JSON key used here, type)])
SPEC = [
    ("MetaData", "object", [
        ("UnitName", "UnitName", "String"), ("PlayerName", "PlayerName", "String"),
        ("Own/En", "OwnEn", "Int"), ("OpOrdNumber", "OpOrdNumber", "Int"),
        ("OpOrdInfo", "OpOrdInfo", "String"), ("Mission", "Mission", "String"),
        ("No of Phases", "NoOfPhases", "Int"), ("PrelimOps", "PrelimOps", "String")]),
    ("PrelimOpsInfo", "array", [
        ("UnitName", "UnitName", "String"), ("PrelimOps", "PrelimOps", "String"),
        ("Task", "Task", "Int"), ("TaskedUnit", "TaskedUnit", "String"),
        ("DTG", "DTG", "DTG"), ("Remarks", "Remarks", "String")]),
    ("PhaseInfo", "array", [
        ("UnitName", "UnitName", "String"), ("PhNumer", "PhNumer", "Int"),
        ("Task", "Task", "Int")]),
    ("Tasking", "array", [
        ("Phaseno", "Phaseno", "Int"), ("UnitName", "UnitName", "String"),
        ("Task", "Task", "Int"), ("RelatedTo", "RelatedTo", "String"),
        ("RelatedToPuropse", "RelatedToPuropse", "String"),
        ("Related from", "RelatedFrom", "String"), ("Objective", "Objective", "String"),
        ("TimingType", "TimingType", "Int"), ("DTG", "DTG", "DTG"),
        ("Success Signal", "SuccessSignal", "String"), ("Formation", "Formation", "Int"),
        ("StartLoc", "StartLoc", "GRs"), ("Remarks", "Remarks", "String")]),
    ("Grouping", "array", [
        ("UnitName", "UnitName", "String"), ("Qty", "Qty", "Int"),
        ("GroupedTo", "GroupedTo", "String"), ("Phaseno", "Phaseno", "Int"),
        ("Duration", "Duration", "Int"), ("FromDTG", "FromDTG", "DTG"),
        ("ToDTG", "ToDTG", "DTG"), ("DTG", "DTG", "String"),
        ("Grouped Unit", "GroupedUnit", "String"), ("Remarks", "Remarks", "String")]),
    ("Area Defining", "array", [
        ("AreaType", "AreaType", "String"), ("Phaseno", "Phaseno", "Int"),
        ("Location/Polygon", "LocationPolygon", "Loc"), ("RelatedTask", "RelatedTask", "String"),
        ("DTG", "DTG", "DTG"), ("Remarks", "Remarks", "String")]),
    ("UnitData", "array", [
        ("UnitName", "UnitName", "String"), ("Phaseno", "Phaseno", "Int"),
        ("Location/Polygon", "LocationPolygon", "Loc"), ("RelatedTask", "RelatedTask", "String"),
        ("DTG", "DTG", "DTG"), ("Remarks", "Remarks", "String")]),
    ("SitInfo", "array", [
        ("UnitName", "UnitName", "String"), ("Ensit", "Ensit", "String"),
        ("Own Sit", "OwnSit", "String")]),
    ("OwnSitInfo", "array", [
        ("UnitName", "UnitName", "String"), ("OwnSit", "OwnSit", "String"),
        ("SubUnit", "SubUnit", "String"), ("Task", "Task", "Str")]),
    ("Comd&Electr", "array", [
        ("HQName", "HQName", "String"), ("PhNum", "PhNum", "String"),
        ("Loc", "Loc", "String"), ("Remarks", "Remarks", "Str")]),
]
# the spec's table name -> the JSON key used here, where they differ
TABLE_KEY = {"Area Defining": "AreaDefining", "Comd&Electr": "ComdElectr"}


# the document abbreviates String to Str in two cells; they are the same type
_TYPE_ALIAS = {"Str": "String"}


def _norm_type(kind: str) -> str:
    return _TYPE_ALIAS.get(kind, kind)


def table_key(name: str) -> str:
    return TABLE_KEY.get(name, name)


def check_schema() -> list[str]:
    from app.schema_v2 import schema, lexicon
    S, L = schema(), lexicon()
    problems = []
    declared = [k for k in S if k != "schema_version"]
    expected = [table_key(t) for t, _, _ in SPEC]
    if declared != expected:
        problems.append(f"table order/set differs:\n    spec   {expected}\n    schema {declared}")
    for name, card, attrs in SPEC:
        key = table_key(name)
        if key not in S:
            problems.append(f"{key}: table missing from the schema")
            continue
        got_card = "object" if isinstance(S[key], dict) else "array"
        if got_card != card:
            problems.append(f"{key}: spec says {card}, schema is {got_card}")
        row = S[key] if isinstance(S[key], dict) else S[key][0]
        got = list(row.keys())
        want = [j for _, j, _ in attrs]
        if got != want:
            missing, extra = [k for k in want if k not in got], [k for k in got if k not in want]
            if missing or extra:
                problems.append(f"{key}: attributes differ — missing {missing or '[]'}, extra {extra or '[]'}")
            else:
                problems.append(f"{key}: attribute ORDER differs\n    spec   {want}\n    schema {got}")
        for spec_name, jkey, kind in attrs:
            got_kind = L["field_types"].get(key, {}).get(jkey)
            if got_kind is None:
                problems.append(f"{key}.{jkey}: no declared type")
            elif _norm_type(got_kind) != _norm_type(kind):
                problems.append(f"{key}.{jkey}: spec type {kind}, declared {got_kind}")
    return problems


def check_record(path: Path) -> list[str]:
    """Hierarchy check: every table present, right container, no stray or missing attributes."""
    problems = []
    try:
        rec = json.loads(path.read_text())
    except Exception as e:
        return [f"{path.name}: not valid JSON ({e})"]
    if not isinstance(rec, dict):
        return [f"{path.name}: root is {type(rec).__name__}, must be an object"]
    for name, card, attrs in SPEC:
        key = table_key(name)
        if key not in rec:
            problems.append(f"{path.name}: {key} missing")
            continue
        want = {j for _, j, _ in attrs}
        if card == "object":
            if not isinstance(rec[key], dict):
                problems.append(f"{path.name}: {key} must be an object")
                continue
            rows = [rec[key]]
        else:
            if not isinstance(rec[key], list):
                problems.append(f"{path.name}: {key} must be an array")
                continue
            rows = rec[key]
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                problems.append(f"{path.name}: {key}[{i}] is not an object")
                continue
            got = set(row)
            if got - want:
                problems.append(f"{path.name}: {key}[{i}] has attributes not in the spec: {sorted(got - want)}")
            if want - got:
                problems.append(f"{path.name}: {key}[{i}] is missing: {sorted(want - got)}")
    stray = set(rec) - {table_key(t) for t, _, _ in SPEC} - {"schema_version"}
    if stray:
        problems.append(f"{path.name}: keys that are not tables in the spec: {sorted(stray)}")
    return problems


def main(argv):
    print("=" * 72)
    print("1 · SCHEMA vs SPECIFICATION")
    print("=" * 72)
    p = check_schema()
    print("  CONFORMS — tables, order, attributes, attribute order and types all match."
          if not p else "")
    for x in p:
        print("  MISMATCH:", x)

    print()
    print("=" * 72)
    print("2 · RECORD HIERARCHY  (gold files, then any file given on the command line)")
    print("=" * 72)
    paths = [d / f"{d.name}.json" for d in sorted((ROOT / "assets/examples").iterdir())
             if d.is_dir() and (d / f"{d.name}.json").exists()]
    paths += [Path(a) for a in argv[1:]]
    bad = 0
    for path in paths:
        probs = check_record(path)
        bad += len(probs)
        print(f"  {'OK  ' if not probs else 'FAIL'}  {path.parent.name}/{path.name}")
        for x in probs[:6]:
            print("        ", x)
    print()
    print(f"  {len(paths)} record(s) checked, {bad} problem(s)")
    return 1 if (p or bad) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
