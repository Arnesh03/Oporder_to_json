from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any, List, Tuple

from .logger import get_logger

logger = get_logger("validators")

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

        logger.error("Unsupported validate_shape signature: %s", params)
        return False, [f"Unsupported validate_shape signature: {params}"]

    except Exception as e:
        logger.exception("Shape validator exception")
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
        logger.exception("Semantic validator exception")
        return False, [f"Semantic validator exception: {e}"], []


# Small models get these right in substance and wrong in form: they answer "occupies" for a lexicon
# that says "occupy", and invent a self-describing key when the schema hands them a bare
# "coa_summary": "" with no explanation. Each rule below recovers an answer the validator would
# otherwise throw away — folding an alias keeps text that EXTRA_KEY discards, lemmatising puts a
# correct verb into the lexicon's spelling. Nothing here deletes a record or fills a blank: a
# stub the model left empty stays empty and stays an error, because that is a real extraction
# miss and hiding it would only turn the badge green.
_FIELD_ALIASES: dict[Tuple[str, ...], dict[str, str]] = {
    ("situation", "enemy"): {
        "most_likely_course_of_action": "coa_summary",
        "most_likely_coa": "coa_summary",
        "enemy_coa": "coa_summary",
    },
}


def _dig(obj: Any, path: Tuple[str, ...]) -> Any:
    for key in path:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def _text(value: Any) -> str:
    return str(value or "").strip()


def _fold_aliases(obj: Any, changes: List[str]) -> None:
    """Move a known alias into its canonical field, but only when that field is empty."""
    for path, aliases in _FIELD_ALIASES.items():
        node = _dig(obj, path)
        if not isinstance(node, dict):
            continue
        for alias, canonical in aliases.items():
            # Both must be known to the schema template, and the canonical one must be unfilled:
            # if it already holds text, the alias is genuinely extra and stays for a human to see.
            if alias not in node or canonical not in node:
                continue
            if _text(node[alias]) and not _text(node[canonical]):
                node[canonical] = node.pop(alias)
                changes.append(f"{'.'.join(path)}: {alias} -> {canonical}")


def _lemma_candidates(verb: str):
    v = verb.strip().lower().replace(" ", "_")
    yield v
    if v.endswith("ies"):
        yield v[:-3] + "y"
    if v.endswith("es"):
        yield v[:-2]
    if v.endswith("s"):
        yield v[:-1]
    if v.endswith("ing"):
        yield v[:-3]
        yield v[:-3] + "e"
    if v.endswith("ed"):
        yield v[:-2]
        yield v[:-1]


def _canonical_verb(verb: Any, task_verbs: set) -> Any:
    """'occupies' -> 'occupy'. A candidate is accepted only if the lexicon actually lists it, so a
    verb with no doctrinal equivalent ('serves') is left alone to be reported as a warning."""
    if not isinstance(verb, str) or verb in task_verbs:
        return verb
    for candidate in _lemma_candidates(verb):
        if candidate in task_verbs:
            return candidate
    return verb


def _name_empty_time(time_obj: Any, time_kinds: set, changes: List[str], where: str) -> None:
    """An empty TimeSpec is 'none' in the lexicon. A time that carries a value but no kind is a
    real miss, so it keeps its blank kind and the warning that goes with it."""
    if not isinstance(time_obj, dict) or "none" not in time_kinds:
        return
    if _text(time_obj.get("kind")):
        return
    if any(_text(v) for k, v in time_obj.items() if k != "kind"):
        return
    time_obj["kind"] = "none"
    changes.append(f"{where}.time.kind -> none")


def normalize_document(obj: Any) -> Any:
    """Put doctrinally-correct answers into the lexicon's words, in place. Returns the same object."""
    if not isinstance(obj, dict):
        return obj

    global _LEXICON_OBJ
    if _LEXICON_OBJ is None:
        try:
            _LEXICON_OBJ = _get_lexicon_obj()
        except FileNotFoundError:
            logger.warning("No lexicon found; skipping normalisation")
            return obj

    task_verbs = set(_LEXICON_OBJ.get("task_verbs", []))
    time_kinds = set(_LEXICON_OBJ.get("time_kinds", []))
    changes: List[str] = []

    _fold_aliases(obj, changes)

    mission = obj.get("mission")
    if isinstance(mission, dict):
        fixed = _canonical_verb(mission.get("task_verb"), task_verbs)
        if fixed != mission.get("task_verb"):
            changes.append(f"mission.task_verb: {mission['task_verb']!r} -> {fixed!r}")
            mission["task_verb"] = fixed
        _name_empty_time(mission.get("time"), time_kinds, changes, "mission")

    for idx, task in enumerate(obj.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        fixed = _canonical_verb(task.get("task_verb"), task_verbs)
        if fixed != task.get("task_verb"):
            changes.append(f"tasks[{idx}].task_verb: {task['task_verb']!r} -> {fixed!r}")
            task["task_verb"] = fixed
        _name_empty_time(task.get("time"), time_kinds, changes, f"tasks[{idx}]")

    if changes:
        logger.info("Normalised %d value(s) to lexicon form:", len(changes))
        for c in changes:
            logger.info("  %s", c)
    return obj


def validate_report(obj: Any) -> Tuple[bool, List[str], List[str]]:
    """Return (ok, errors, warnings)."""
    ok1, e1 = _shape_validate(obj)
    ok2, e2, w2 = _semantic_validate(obj)
    ok = bool(ok1) and bool(ok2) and (len(e1) == 0) and (len(e2) == 0)
    
    if not ok:
        logger.warning("Validation failed: %d shape errors, %d semantic errors, %d warnings", len(e1), len(e2), len(w2))
    else:
        logger.info("Validation passed! %d warnings", len(w2))
        
    return ok, (e1 + e2), w2


def validate_all(obj: Any) -> Tuple[bool, List[str]]:
    """Back-compat: returns (ok, issues). Warnings are included as 'WARN: ...'."""
    ok, errors, warnings = validate_report(obj)
    issues = list(errors) + [f"WARN: {w}" for w in warnings]
    return ok and (len(errors) == 0), issues
