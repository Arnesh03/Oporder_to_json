from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
    # Doctrine and this schema name the same paragraphs differently. Asked to emit every section,
    # the model reaches for the doctrinal heading it knows — so the content arrives correct and
    # filed under the wrong name, and a strict shape check throws it away as an unknown key.
    (): {
        "administration_and_logistics": "sustainment",
        "admin_and_log": "sustainment",
        "service_support": "sustainment",
        "command_and_electronics": "command_and_signal",
        "command_and_control": "command_and_signal",
        "coordinating_instr": "coordinating_instructions",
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


def _is_empty(value: Any) -> bool:
    """True when a value carries no information. Whole schema sections are nested dicts of blank
    strings and empty lists, so emptiness has to be judged recursively rather than by truthiness:
    {"text": "", "refs": []} is empty, while {"text": "x"} is not."""
    if isinstance(value, dict):
        return all(_is_empty(v) for v in value.values())
    if isinstance(value, list):
        return all(_is_empty(v) for v in value)
    if isinstance(value, bool):
        return value is False
    if value is None:
        return True
    return not str(value).strip()


def _fold_aliases(obj: Any, changes: List[str]) -> None:
    """Move a known alias into its canonical field, never over the top of real content."""
    for path, aliases in _FIELD_ALIASES.items():
        node = _dig(obj, path) if path else obj
        if not isinstance(node, dict):
            continue
        where = ".".join(path) if path else "(root)"
        for alias, canonical in aliases.items():
            if alias not in node:
                continue
            # The canonical key missing entirely means the model filed a whole section under the
            # doctrinal heading instead. Renaming loses nothing, so it is safe to do outright.
            if canonical not in node:
                node[canonical] = node.pop(alias)
                changes.append(f"{where}: {alias} -> {canonical} (renamed)")
                continue
            # Both present: fold only into an empty canonical. If it already holds content the
            # alias is genuinely extra and stays put, so a human sees the clash rather than
            # having one of the two silently discarded.
            if _is_empty(node[canonical]) and not _is_empty(node[alias]):
                node[canonical] = node.pop(alias)
                changes.append(f"{where}: {alias} -> {canonical}")


# Variants that denote exactly the same doctrinal act as a lexicon term, so folding them is a
# spelling fix and not a change of meaning. These come from the model transcribing the order's
# own words: an order says "C Company serves as battalion reserve", the model writes
# 'serve_as_reserve', and the lexicon's word for that act is 'act_as_reserve'. The suffix
# stripping in _lemma_candidates cannot bridge that, because the stem itself differs.
_VERB_SYNONYMS = {
    "serve_as_reserve": "act_as_reserve",
    "serves_as_reserve": "act_as_reserve",
    "act_as_battalion_reserve": "act_as_reserve",
    "serve_as_battalion_reserve": "act_as_reserve",
    "in_reserve": "act_as_reserve",
    "reserve": "act_as_reserve",
    "neutralise": "neutralize",
    "reconnoitre": "reconnoiter",
    "isolate_objective": "isolate",
}

# Where the lexicon offers both a general verb and a specific one for the same act, the general
# one is replaced by the specific one ONLY when the order text uses the specific phrase about
# that unit. The lexicon lists 'support', 'provide_fire_support' and 'support_by_fire' as three
# separate entries, so a model that reads "B Company provides support by fire" has three valid
# ways to write one fact and gold accepts one. Each entry is canonical -> (generals, phrase).
#
# The replacement stays inside one family on purpose. Promoting 'support' to 'support_by_fire' on
# the order's own words is a form correction; rewriting 'attack' into 'support_by_fire' would be
# this code overruling the model's reading of the document, which normalisation must never do.
_VERB_SPECIALISATIONS = {
    "support_by_fire": (("support", "provide_fire_support", "fire_support"), "support by fire"),
    "occupy_defensive_position": (("occupy",), "defensive position"),
    "establish_blocking_position": (("establish", "block"), "blocking position"),
}

_UNIT_WORD_EXPANSIONS = {
    "coy": "company", "comp": "company", "bn": "battalion", "pl": "platoon",
    "pln": "platoon", "plt": "platoon", "regt": "regiment", "bde": "brigade",
    "det": "detachment", "sqn": "squadron", "bty": "battery",
}

_TIME_TOKEN = re.compile(
    r"\b\d{4}Z\b|\b\d{6}Z\b|\bH\s*-\s*hour\b|\bNLT\b|\bnot later than\b"
    r"|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)",
    re.IGNORECASE)


_UNIT_HEAD_WORDS = frozenset(_UNIT_WORD_EXPANSIONS.values()) | frozenset(_UNIT_WORD_EXPANSIONS)


def _surface_forms(unit_id: str) -> List[str]:
    """How an order is likely to spell a unit id. 'A_Coy' -> ['a company', 'a coy', ...].

    Both id conventions occur in the corpus — BN_OPORD_EASY_2 was extracted once as 'A_Coy' and
    once as 'COY_A' — while the order itself writes "A Company" either way. So when an id is a
    head word plus a short designator, both orders are emitted; otherwise matching depends on
    which convention the extraction happened to use, which is not a fact about the document.
    """
    if not isinstance(unit_id, str) or not unit_id.strip():
        return []
    words = [w for w in re.split(r"[_\s]+", unit_id.strip().lower()) if w]
    if not words:
        return []
    forms = {" ".join(words)}
    # 'P2' and 'PHASE_2' are both written "PHASE 2" in the order.
    phase = re.fullmatch(r"(?:p|ph|phase)\s*[_-]?\s*(\w+)", " ".join(words))
    if phase:
        forms.add(f"phase {phase.group(1)}")
    expanded = [_UNIT_WORD_EXPANSIONS.get(w, w) for w in words]
    forms.add(" ".join(expanded))
    # 'COY_A' and 'A_Coy' name the same company; an order writes one of them as "A Company".
    if len(expanded) == 2:
        head, other = expanded
        if head in _UNIT_HEAD_WORDS and len(other) <= 3:
            forms.add(f"{other} {head}")
            forms.add(f"{words[1]} {words[0]}")
        elif expanded[1] in _UNIT_HEAD_WORDS and len(expanded[0]) <= 3:
            forms.add(f"{expanded[1]} {expanded[0]}")
            forms.add(f"{words[1]} {words[0]}")
    return sorted(forms)


def _conjoined_mentions(unit_id: str, sentence: str) -> bool:
    """Does a conjoined plural like "A and B Companies" name this unit?

    Orders routinely give two companies one instruction in one breath — BN_OPORD_EASYMED_1 says
    "H-hour for A and B Companies' assaults is planned as 0630Z 24 May 25" — and that sentence is
    the only place either company is given a time. Matching 'a company' or 'company a' against it
    fails, so a gate that reads scope off unit mentions concludes the order timed neither one.

    The designator run is parsed rather than pattern-matched in one expression: find a run of
    short tokens joined by commas or "and" immediately before the head word, then check whether
    this unit's designator is one of them. "for A and B Companies" yields ['a', 'b'], so A_Coy
    and B_Coy match while C_Coy does not.
    """
    words = [w for w in re.split(r"[_\s]+", (unit_id or "").strip().lower()) if w]
    if len(words) != 2:
        return False
    head = _UNIT_WORD_EXPANSIONS.get(words[1], words[1])
    designator = words[0]
    if head not in _UNIT_HEAD_WORDS:
        head = _UNIT_WORD_EXPANSIONS.get(words[0], words[0])
        designator = words[1]
        if head not in _UNIT_HEAD_WORDS:
            return False
    plural = head[:-1] + "ies" if head.endswith("y") else head + "s"
    run = r"[A-Za-z0-9]{1,3}(?:\s*(?:,|and)\s*[A-Za-z0-9]{1,3})+"
    for m in re.finditer(rf"\b({run})\s+(?:{re.escape(plural)}|{re.escape(head)})\b",
                         sentence, re.IGNORECASE):
        tokens = [t.strip().lower() for t in re.split(r"\s*(?:,|and)\s*", m.group(1)) if t.strip()]
        if designator in tokens:
            return True
    return False


def _sentences_about(unit_id: str, order_text: str) -> List[str]:
    """The order's sentences that name this unit. Empty when the text or the id is unusable.

    Matching is on word boundaries, not raw substrings. Without that, the form 'company a' built
    from the id 'COY_A' matches inside "support company after seizure of OBJ JUNCTION" — a
    sentence about resupply that mentions no time — and the caller then concludes the order gives
    A Company no time and discards a correct one.
    """
    if not order_text or not unit_id:
        return []
    forms = [f for f in _surface_forms(unit_id) + [unit_id.strip().lower()] if f]
    if not forms:
        return []
    pattern = re.compile("|".join(r"\b" + re.escape(f) + r"\b" for f in sorted(set(forms))),
                         re.IGNORECASE)
    flat = re.sub(r"\s+", " ", order_text)
    return [sentence for sentence in re.split(r"(?<=[.;:])\s+", flat)
            if pattern.search(sentence) or _conjoined_mentions(unit_id, sentence)]


def _specialise_verb(verb: Any, unit_id: Any, order_text: str, task_verbs: set) -> Any:
    """Promote a general verb to the specific lexicon term the order actually uses."""
    if not isinstance(verb, str) or not order_text:
        return verb
    sentences = " ".join(_sentences_about(str(unit_id or ""), order_text)).lower()
    if not sentences:
        return verb
    for canonical, (generals, phrase) in _VERB_SPECIALISATIONS.items():
        if verb in generals and canonical in task_verbs and phrase in sentences:
            return canonical
    return verb


def _phase_scoped_times(order_text: str) -> bool:
    """Does this order hang its clock times off phases rather than units?

    Both conventions appear in the corpus. BN_OPORD_EASY_2 scopes time to a unit ("H-hour for A
    Company's assault is 0630Z 20 May 25") and gives the other companies none. BN_OPORD_EASYMED_2
    scopes it to a phase ("PHASE 1 begins at 0600Z 26 May 25", "Planned H-hour for PHASE 2
    assaults is 0730Z 26 May 25") and every task in a phase inherits it. A gate that knows only
    the first convention strips three correct times out of the second kind of order.
    """
    if not order_text:
        return False
    flat = re.sub(r"\s+", " ", order_text)
    for sentence in re.split(r"(?<=[.;:])\s+", flat):
        if re.search(r"\bphase\b", sentence, re.IGNORECASE) and _TIME_TOKEN.search(sentence):
            return True
    return False


def _gate_absolute_time(task: Dict[str, Any], order_text: str, time_kinds: set,
                        changes: List[str], where: str) -> None:
    """Drop an absolute time the order never gave this task, by unit or by phase.

    These orders state one clock time and scope it to one company — "H-hour for A Company's
    assault is 0630Z 20 May 25" — and the model then stamps it on every task it emits. Measured
    on the gold set, that invented time was the second largest source of field errors after the
    verb vocabulary: four of sixteen tasks carried kind 'absolute' where gold says 'none'.

    A time therefore survives if the order gives one to the task's unit OR to the task's phase,
    and the gate abstains whenever it cannot establish scope at all — no sentence names the unit,
    or the order times its phases and this task has no phase to check. Abstaining keeps whatever
    the model produced, which is the safe direction: a time wrongly kept costs one field, while a
    time wrongly dropped costs a field that was already right.

    The known limit is that scope is read off sentence membership, so a sentence naming two units
    licenses the time for both.
    """
    if not order_text or "none" not in time_kinds:
        return
    time_obj = task.get("time")
    if not isinstance(time_obj, dict) or _text(time_obj.get("kind")) != "absolute":
        return

    unit_sentences = " ".join(_sentences_about(_text(task.get("unit")), order_text))
    if not unit_sentences or _TIME_TOKEN.search(unit_sentences):
        return

    phase_id = _text(task.get("phase_id"))
    if phase_id:
        phase_sentences = " ".join(_sentences_about(phase_id, order_text))
        if _TIME_TOKEN.search(phase_sentences):
            return
    elif _phase_scoped_times(order_text):
        return  # the order times its phases and this task has no phase; not ours to judge

    time_obj["kind"] = "none"
    for field in ("start_iso", "end_iso", "reference", "offset_minutes"):
        if field in time_obj:
            time_obj[field] = "" if isinstance(time_obj.get(field), str) else None
    changes.append(f"{where}.time: absolute time dropped, the order gives "
                   f"{_text(task.get('unit')) or 'this unit'} none, by unit or phase")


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
    synonym = _VERB_SYNONYMS.get(verb.strip().lower().replace(" ", "_"))
    if synonym and synonym in task_verbs:
        return synonym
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


def _echelon_from_unit_type(unit_type: Any, echelons: set) -> str:
    """'InfantryCompany' -> 'company'. The model reliably gets unit_type right and then stamps
    every unit with the order's own echelon, so a company ends up labelled 'battalion'. The type
    already carries the answer, so this reads it rather than guessing. Generic lowercase types
    ('armor', 'engineer') name no echelon and are left alone."""
    name = str(unit_type or "")
    if not name or name[:1].islower():
        return ""
    lowered = name.lower()
    # Longest suffix first, so 'ArtilleryBattalion' is not matched by a shorter echelon word.
    for ech in sorted(echelons, key=len, reverse=True):
        if lowered.endswith(ech):
            return ech
    return ""


def _fix_echelons(obj: Any, echelons: set, changes: List[str]) -> None:
    grouping = obj.get("grouping")
    if not isinstance(grouping, dict):
        return
    for idx, unit in enumerate(grouping.get("units") or []):
        if not isinstance(unit, dict) or "echelon" not in unit:
            continue
        derived = _echelon_from_unit_type(unit.get("unit_type"), echelons)
        if derived and derived != _text(unit.get("echelon")):
            changes.append(
                f"grouping.units[{idx}].echelon: {unit.get('echelon')!r} -> {derived!r} "
                f"(from unit_type {unit.get('unit_type')!r})"
            )
            unit["echelon"] = derived


def normalize_document(obj: Any, order_text: str = "") -> Any:
    """Put doctrinally-correct answers into the lexicon's words, in place. Returns the same object.

    `order_text` is optional and enables the two steps that need evidence from the document —
    promoting a general verb to the specific one the order uses, and dropping an absolute time
    the order never gave that unit. Without it those steps are skipped and nothing else changes,
    so every existing caller keeps its old behaviour.
    """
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
    echelons = set(_LEXICON_OBJ.get("echelons", []))
    changes: List[str] = []

    _fold_aliases(obj, changes)
    _fix_echelons(obj, echelons, changes)

    mission = obj.get("mission")
    if isinstance(mission, dict):
        fixed = _canonical_verb(mission.get("task_verb"), task_verbs)
        fixed = _specialise_verb(fixed, (mission.get("unit") or obj.get("issuing_unit")),
                                 order_text, task_verbs)
        if fixed != mission.get("task_verb"):
            changes.append(f"mission.task_verb: {mission['task_verb']!r} -> {fixed!r}")
            mission["task_verb"] = fixed
        _name_empty_time(mission.get("time"), time_kinds, changes, "mission")

    for idx, task in enumerate(obj.get("tasks") or []):
        if not isinstance(task, dict):
            continue
        fixed = _canonical_verb(task.get("task_verb"), task_verbs)
        fixed = _specialise_verb(fixed, task.get("unit"), order_text, task_verbs)
        if fixed != task.get("task_verb"):
            changes.append(f"tasks[{idx}].task_verb: {task['task_verb']!r} -> {fixed!r}")
            task["task_verb"] = fixed
        _gate_absolute_time(task, order_text, time_kinds, changes, f"tasks[{idx}]")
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
