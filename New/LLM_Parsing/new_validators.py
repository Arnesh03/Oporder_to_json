from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any, List, Tuple

# Validators live in assets/validators/
import assets.validators.battalion_schema_shape_validator as shape_mod
import assets.validators.battalion_schema_validator as sem_mod

ROOT = Path(__file__).resolve().parents[1]  # opord2json/
ASSETS = ROOT / "assets"

DEFAULT_SCHEMA_PATH = ASSETS / "schema" / "battalion_opord_schema_v1.json"
DEFAULT_LEXICON_PATH = ASSETS / "lexicon" / "battalion_opord_lexicon_v1.json"


def _load_json(p: Path) -> Any:
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


_SCHEMA_OBJ = None
_LEXICON_OBJ = None


def _get_schema_obj() -> Any:
    if DEFAULT_SCHEMA_PATH.exists():
        return _load_json(DEFAULT_SCHEMA_PATH)

    # Best-effort fallbacks for older layouts
    if hasattr(shape_mod, "SCHEMA_PATH"):
        sp = Path(getattr(shape_mod, "SCHEMA_PATH"))
        if sp.exists():
            return _load_json(sp)
    if hasattr(sem_mod, "SCHEMA_PATH"):
        sp = Path(getattr(sem_mod, "SCHEMA_PATH"))
        if sp.exists():
            return _load_json(sp)

    raise FileNotFoundError(f"Schema JSON not found (expected {DEFAULT_SCHEMA_PATH}).")


def _get_lexicon_obj() -> Any:
    if DEFAULT_LEXICON_PATH.exists():
        return _load_json(DEFAULT_LEXICON_PATH)

    # Best-effort fallback (may be legacy path inside the validator)
    if hasattr(sem_mod, "load_lexicon"):
        lex = sem_mod.load_lexicon()
        if isinstance(lex, dict):
            return lex

    raise FileNotFoundError(f"Lexicon JSON not found (expected {DEFAULT_LEXICON_PATH}).")


def _shape_validate(obj: Any) -> Tuple[bool, List[str]]:
    """Run shape validator and return (ok, errors_as_strings)."""
    global _SCHEMA_OBJ
    if _SCHEMA_OBJ is None:
        _SCHEMA_OBJ = _get_schema_obj()

    fn = shape_mod.validate_shape
    params = list(inspect.signature(fn).parameters.keys())
    errors: List[str] = []

    try:
        # Style 1: validate_shape(obj)
        if len(params) == 1:
            res = fn(obj)

            if isinstance(res, tuple) and len(res) == 2:
                ok, errs = res
                return bool(ok), [str(e) for e in (errs or [])]
            if isinstance(res, list):
                return len(res) == 0, [str(e) for e in res]
            if isinstance(res, bool):
                return bool(res), []

            return True, []

        # Style 2: validate_shape(schema_node, data_node, path, errors)
        if len(params) >= 4:
            res = fn(_SCHEMA_OBJ, obj, "$", errors)

            if isinstance(res, tuple) and len(res) == 2:
                ok, errs = res
                combined = list(errors) + [str(e) for e in (errs or [])]
                return bool(ok) and (len(combined) == 0), [str(e) for e in combined]

            if isinstance(res, list):
                combined = list(errors) + [str(e) for e in res]
                return len(combined) == 0, [str(e) for e in combined]

            # Usually returns None but mutates `errors`
            return len(errors) == 0, [str(e) for e in errors]

        return False, [f"Unsupported validate_shape signature: {params}"]

    except Exception as e:
        return False, [f"Shape validator exception: {e}"]


def _semantic_validate(obj: Any) -> Tuple[bool, List[str], List[str]]:
    """Run semantic validator and return (ok, errors_as_strings, warnings_as_strings)."""
    global _LEXICON_OBJ
    if _LEXICON_OBJ is None:
        _LEXICON_OBJ = _get_lexicon_obj()

    # Canonical current API: validate_document(doc, lex) -> (errors, warnings)
    if not hasattr(sem_mod, "validate_document"):
        return False, ["Semantic validator missing: sem_mod.validate_document(...)"], []

    try:
        errs, warns = sem_mod.validate_document(obj, _LEXICON_OBJ)

        out_e: List[str] = []
        out_w: List[str] = []

        for x in (errs or []):
            try:
                code, path, msg = x
                out_e.append(f"{code} at {path}: {msg}")
            except Exception:
                out_e.append(str(x))

        for x in (warns or []):
            try:
                code, path, msg = x
                out_w.append(f"{code} at {path}: {msg}")
            except Exception:
                out_w.append(str(x))

        return len(out_e) == 0, out_e, out_w

    except Exception as e:
        return False, [f"Semantic validator exception: {e}"], []


def validate_report(obj: Any) -> Tuple[bool, List[str], List[str]]:
    """Return (ok, errors, warnings)."""
    ok1, e1 = _shape_validate(obj)
    ok2, e2, w2 = _semantic_validate(obj)
    ok = bool(ok1) and bool(ok2) and (len(e1) == 0) and (len(e2) == 0)
    return ok, (e1 + e2), w2


def validate_all(obj: Any) -> Tuple[bool, List[str]]:
    """Back-compat: returns (ok, issues). Warnings are included as 'WARN: ...'."""
    ok, errors, warnings = validate_report(obj)
    issues = list(errors) + [f"WARN: {w}" for w in warnings]
    return ok and (len(errors) == 0), issues
