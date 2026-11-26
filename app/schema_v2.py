"""The DB-from-Op-Order schema (v2): template, validation and conversion from v1.

The specification is a set of ten tables rather than a nested document, so the record is one
object with one key per table: MetaData is a single object, the other nine are arrays of rows.

Field names are reproduced exactly as the specification writes them, including `PhNumer` and
`RelatedToPuropse`; renaming them here would quietly diverge from the document everyone else
is working to. Names containing a space or a slash are closed up (`No of Phases` ->
`NoOfPhases`, `Own/En` -> `OwnEn`) because those are not addressable as JSON keys in code.
"""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "assets/schema/opord_db_schema_v2.json"
LEXICON_PATH = ROOT / "assets/lexicon/opord_db_lexicon_v2.json"

_SCHEMA: dict | None = None
_LEX: dict | None = None


def schema() -> dict:
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = json.loads(SCHEMA_PATH.read_text())
    return _SCHEMA


def lexicon() -> dict:
    global _LEX
    if _LEX is None:
        _LEX = json.loads(LEXICON_PATH.read_text())
    return _LEX


def template() -> dict:
    """A complete record with every table present and empty.

    This is the same structural guarantee the v1 pipeline relied on: a generator can only
    fill tables that already exist, so a missing table is unreachable rather than unlikely.
    """
    out = deepcopy(schema())
    for k, v in out.items():
        if isinstance(v, list):
            out[k] = []
    return out


def tables() -> list[str]:
    return [k for k in schema() if k != "schema_version"]


def row_template(table: str) -> dict:
    v = schema()[table]
    return deepcopy(v[0] if isinstance(v, list) else v)


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate(obj: Any) -> tuple[bool, list[str], list[str]]:
    """Shape, then types, then the closed enumerations. Returns (ok, errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(obj, dict):
        return False, ["Record must be a JSON object."], []

    lex = lexicon()
    card = lex["table_cardinality"]
    types = lex["field_types"]

    for t in tables():
        if t not in obj:
            errors.append(f"{t}: table missing from the record.")
            continue
        want_obj = card[t] == "object"
        if want_obj and not isinstance(obj[t], dict):
            errors.append(f"{t}: must be an object.")
            continue
        if not want_obj and not isinstance(obj[t], list):
            errors.append(f"{t}: must be an array of rows.")
            continue

        rows = [obj[t]] if want_obj else obj[t]
        allowed = set(types[t])
        for i, row in enumerate(rows):
            where = t if want_obj else f"{t}[{i}]"
            if not isinstance(row, dict):
                errors.append(f"{where}: row must be an object.")
                continue
            for extra in sorted(set(row) - allowed):
                errors.append(f"{where}.{extra}: not an attribute of {t}.")
            for field, kind in types[t].items():
                if field not in row:
                    errors.append(f"{where}.{field}: attribute missing.")
                    continue
                val = row[field]
                if val in (None, ""):
                    continue
                if kind == "Int" and not _is_int(val):
                    # the spec codes several Int fields by name as well as by number, so a
                    # string here is a warning rather than an error
                    warnings.append(f"{where}.{field}: specified Int, got {type(val).__name__} {val!r}.")
                elif kind in ("String", "DTG", "Loc", "GRs") and not isinstance(val, str):
                    errors.append(f"{where}.{field}: specified {kind}, got {type(val).__name__}.")

            for field in ("Task", "RelatedToPuropse", "Duration", "TimingType", "Formation", "OwnEn"):
                if field not in row or row[field] in (None, ""):
                    continue
                spec = lex.get(field)
                if not spec or "codes" not in spec:
                    continue
                code = str(row[field])
                if code in spec["codes"]:
                    continue
                named = {v.lower() for v in spec["codes"].values()}
                if str(row[field]).lower() in named:
                    continue
                msg = f"{where}.{field}: {row[field]!r} is not a listed code for {field}."
                (warnings if spec.get("open") else errors).append(msg)

    for extra in sorted(set(obj) - set(tables()) - {"schema_version"}):
        warnings.append(f"{extra}: not a table in the specification.")
    return (not errors), errors, warnings


def from_v1(v1: dict) -> dict:
    """Convert a v1 battalion record to v2 (see scripts/migrate_schema_v2.py for the mapping)."""
    import sys
    sys.path.insert(0, str(ROOT))
    from scripts.migrate_schema_v2 import migrate
    return migrate(v1)[0]
