#!/usr/bin/env python3
import json
import os
import sys
from typing import Any, Dict, List, Tuple

Error = Tuple[str, str, str]  # (code, path, message)


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_lexicon() -> Dict[str, Any]:
    """
    Load canonical lexicon from:
    assets/lexicon/battalion_opord_lexicon_v1.json
    """
    assets_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lex_path = os.path.join(assets_dir, "lexicon", "battalion_opord_lexicon_v1.json")

    try:
        with open(lex_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        print(f"[WARN] Could not find lexicon file at: {lex_path}")
        return {}
    except json.JSONDecodeError as e:
        print(f"[WARN] Failed to parse lexicon JSON at {lex_path}: {e}")
        return {}


def validate_top_level(doc: Dict[str, Any]) -> List[Error]:
    errors: List[Error] = []

    # These are the *final* schema-required top-level keys.
    required_keys = [
        "schema_version",
        "doc_id",
        "classification",
        "echelon",
        "doctrine_source",
        "metadata",
        "terrain",
        "situation",
        "mission",
        "grouping",
        "locations",
        "control_measures",
        "phases",
        "tasks",
    ]

    for k in required_keys:
        if k not in doc:
            errors.append(
                ("MISSING_TOP_LEVEL_KEY", "root", f"Missing required top-level key '{k}'.")
            )

    # Basic type checks (minimal; we don't reject extra keys anymore)
    if not isinstance(doc.get("grouping"), dict):
        errors.append(("TYPE_ERROR", "root.grouping", "Expected 'grouping' to be an object."))
    if not isinstance(doc.get("locations"), list):
        errors.append(("TYPE_ERROR", "root.locations", "Expected 'locations' to be a list."))
    if not isinstance(doc.get("control_measures"), dict):
        errors.append(
            ("TYPE_ERROR", "root.control_measures", "Expected 'control_measures' to be an object.")
        )
    if not isinstance(doc.get("phases"), list):
        errors.append(("TYPE_ERROR", "root.phases", "Expected 'phases' to be a list."))
    if not isinstance(doc.get("tasks"), list):
        errors.append(("TYPE_ERROR", "root.tasks", "Expected 'tasks' to be a list."))

    return errors


def collect_ids(doc: Dict[str, Any]) -> Dict[str, set]:
    grouping = doc.get("grouping", {})
    control_measures = doc.get("control_measures", {})
    phases = doc.get("phases", [])
    tasks = doc.get("tasks", [])
    locations = doc.get("locations", [])

    unit_ids = set()
    for u in grouping.get("units", []):
        uid = u.get("unit_id")
        if isinstance(uid, str) and uid:
            unit_ids.add(uid)

    loc_ids = set()
    for loc in locations:
        lid = loc.get("loc_id")
        if isinstance(lid, str) and lid:
            loc_ids.add(lid)

    cm_ids = set()
    # objectives
    for obj in control_measures.get("objectives", []):
        cid = obj.get("cm_id")
        if isinstance(cid, str) and cid:
            cm_ids.add(cid)
    # phase_lines
    for pl in control_measures.get("phase_lines", []):
        cid = pl.get("cm_id")
        if isinstance(cid, str) and cid:
            cm_ids.add(cid)
    # assembly_areas
    for aa in control_measures.get("assembly_areas", []):
        cid = aa.get("cm_id")
        if isinstance(cid, str) and cid:
            cm_ids.add(cid)
    # boundaries
    for b in control_measures.get("boundaries", []):
        cid = b.get("cm_id")
        if isinstance(cid, str) and cid:
            cm_ids.add(cid)
    # other
    for other in control_measures.get("other", []):
        cid = other.get("cm_id")
        if isinstance(cid, str) and cid:
            cm_ids.add(cid)

    phase_ids = set()
    for p in phases:
        pid = p.get("phase_id")
        if isinstance(pid, str) and pid:
            phase_ids.add(pid)

    task_ids = set()
    for t in tasks:
        tid = t.get("task_id")
        if isinstance(tid, str) and tid:
            task_ids.add(tid)

    return {
        "unit_ids": unit_ids,
        "loc_ids": loc_ids,
        "cm_ids": cm_ids,
        "phase_ids": phase_ids,
        "task_ids": task_ids,
    }


def validate_lexicon_values(doc: Dict[str, Any], lex: Dict[str, Any]) -> List[Error]:
    warnings: List[Error] = []

    # Pull from lexicon (fall back to empty sets if key is missing)
    unit_types = set(lex.get("unit_types", []))
    echelons = set(lex.get("echelons", []))
    relation_types = set(lex.get("relation_types", []))
    location_types = set(lex.get("location_types", []))
    cm_types = set(lex.get("control_measure_types", []))
    task_verbs = set(lex.get("task_verbs", []))
    task_types = set(lex.get("task_types", []))
    time_kinds = set(lex.get("time_kinds", []))

    grouping = doc.get("grouping", {})
    control_measures = doc.get("control_measures", {})
    locations = doc.get("locations", [])
    tasks = doc.get("tasks", [])

    # Units: unit_type, echelon
    for idx, u in enumerate(grouping.get("units", [])):
        ut = u.get("unit_type")
        if isinstance(ut, str) and unit_types and ut not in unit_types:
            warnings.append(
                ("UNKNOWN_UNIT_TYPE", f"grouping.units[{idx}].unit_type",
                 f"Unit type '{ut}' is not in known lexicon.")
            )
        ech = u.get("echelon")
        if isinstance(ech, str) and echelons and ech not in echelons:
            warnings.append(
                ("UNKNOWN_ECHELON", f"grouping.units[{idx}].echelon",
                 f"Echelon '{ech}' is not in known lexicon.")
            )

    # Relations: relation_type
    for idx, r in enumerate(grouping.get("relations", [])):
        rt = r.get("relation_type")
        if isinstance(rt, str) and relation_types and rt not in relation_types:
            warnings.append(
                ("UNKNOWN_RELATION_TYPE", f"grouping.relations[{idx}].relation_type",
                 f"relation_type '{rt}' is not in known lexicon.")
            )

    # Locations: type
    for idx, loc in enumerate(locations):
        lt = loc.get("type")
        if isinstance(lt, str) and location_types and lt not in location_types:
            warnings.append(
                ("UNKNOWN_LOCATION_TYPE", f"locations[{idx}].type",
                 f"Location type '{lt}' is not in known lexicon.")
            )

    # Control measures: type (in .other) — others may just use cm_id+loc_id
    for idx, cm in enumerate(control_measures.get("other", [])):
        cmt = cm.get("type")
        if isinstance(cmt, str) and cm_types and cmt not in cm_types:
            warnings.append(
                ("UNKNOWN_CM_TYPE", f"control_measures.other[{idx}].type",
                 f"Control measure type '{cmt}' is not in known lexicon.")
            )

    # Tasks: task_verb, task_type, time.kind
    for idx, t in enumerate(tasks):
        verb = t.get("task_verb")
        if isinstance(verb, str) and task_verbs and verb not in task_verbs:
            warnings.append(
                ("INVALID_TASK_VERB", f"tasks[{idx}].task_verb",
                 f"task_verb '{verb}' is not allowed.")
            )

        ttype = t.get("task_type")
        if isinstance(ttype, str) and task_types and ttype not in task_types:
            warnings.append(
                ("UNKNOWN_TASK_TYPE", f"tasks[{idx}].task_type",
                 f"task_type '{ttype}' is not in known lexicon.")
            )

        time = t.get("time", {})
        kind = time.get("kind")
        if isinstance(kind, str) and time_kinds and kind not in time_kinds:
            warnings.append(
                ("INVALID_TIME_KIND", f"tasks[{idx}].time.kind",
                 f"Invalid TimeSpec.kind '{kind}'.")
            )

    return warnings


def validate_cross_refs(doc: Dict[str, Any], ids: Dict[str, set]) -> List[Error]:
    errors: List[Error] = []

    unit_ids = ids["unit_ids"]
    loc_ids = ids["loc_ids"]
    cm_ids = ids["cm_ids"]
    phase_ids = ids["phase_ids"]
    task_ids = ids["task_ids"]

    grouping = doc.get("grouping", {})
    tasks = doc.get("tasks", [])
    control_measures = doc.get("control_measures", {})

    # Unit relations: from_unit/to_unit exist
    for idx, r in enumerate(grouping.get("relations", [])):
        fu = r.get("from_unit")
        tu = r.get("to_unit")
        path = f"grouping.relations[{idx}]"
        if isinstance(fu, str) and fu not in unit_ids:
            errors.append(
                ("UNKNOWN_UNIT_REF", f"{path}.from_unit",
                 f"Relation references unknown unit_id '{fu}'.")
            )
        if isinstance(tu, str) and tu not in unit_ids:
            errors.append(
                ("UNKNOWN_UNIT_REF", f"{path}.to_unit",
                 f"Relation references unknown unit_id '{tu}'.")
            )

    # Control measures: loc_ids referenced must exist
    # objectives
    for idx, obj in enumerate(control_measures.get("objectives", [])):
        loc_id = obj.get("loc_id")
        if isinstance(loc_id, str) and loc_id not in loc_ids:
            errors.append(
                ("UNKNOWN_LOC_REF", f"control_measures.objectives[{idx}].loc_id",
                 f"Objective references unknown location id '{loc_id}'.")
            )

    # assembly_areas loc_refs
    for idx, aa in enumerate(control_measures.get("assembly_areas", [])):
        for j, lr in enumerate(aa.get("loc_refs", [])):
            if isinstance(lr, str) and lr not in loc_ids:
                errors.append(
                    ("UNKNOWN_LOC_REF", f"control_measures.assembly_areas[{idx}].loc_refs[{j}]",
                     f"Assembly area references unknown location id '{lr}'.")
                )

    # other loc_id
    for idx, cm in enumerate(control_measures.get("other", [])):
        loc_id = cm.get("loc_id")
        if isinstance(loc_id, str) and loc_id and loc_id not in loc_ids:
            errors.append(
                ("UNKNOWN_LOC_REF", f"control_measures.other[{idx}].loc_id",
                 f"Control measure references unknown location id '{loc_id}'.")
            )

    # Tasks: unit, supported_unit, phase_id, location.loc_id, control_measures[]
    for idx, t in enumerate(tasks):
        path = f"tasks[{idx}]"
        u = t.get("unit")
        su = t.get("supported_unit")
        pid = t.get("phase_id")
        loc = t.get("location", {})
        loc_id = loc.get("loc_id")
        cms = t.get("control_measures", [])

        if isinstance(u, str) and u and u not in unit_ids:
            errors.append(
                ("UNKNOWN_UNIT_REF", f"{path}.unit",
                 f"Task references unknown unit_id '{u}'.")
            )
        if isinstance(su, str) and su and su not in unit_ids:
            errors.append(
                ("UNKNOWN_UNIT_REF", f"{path}.supported_unit",
                 f"Task references unknown supported_unit '{su}'.")
            )
        if isinstance(pid, str) and pid and pid not in phase_ids:
            errors.append(
                ("UNKNOWN_PHASE_REF", f"{path}.phase_id",
                 f"Task references unknown phase_id '{pid}'.")
            )
        if isinstance(loc_id, str) and loc_id and loc_id not in loc_ids:
            errors.append(
                ("UNKNOWN_LOC_REF", f"{path}.location.loc_id",
                 f"Task references unknown location id '{loc_id}'.")
            )

        for j, cm_id in enumerate(cms):
            if isinstance(cm_id, str) and cm_id and cm_id not in cm_ids:
                errors.append(
                    ("UNKNOWN_CM_REF", f"{path}.control_measures[{j}]",
                     f"Task references unknown control measure id '{cm_id}'.")
                )

    # parent/child tasks: if higher_id is used, it must exist
    for idx, t in enumerate(tasks):
        higher = t.get("higher_id")
        if isinstance(higher, str) and higher:
            if higher not in task_ids:
                errors.append(
                    ("UNKNOWN_TASK_REF", f"tasks[{idx}].higher_id",
                     f"Task references unknown higher task_id '{higher}'.")
                )

    return errors


def validate_document(doc: Dict[str, Any], lex: Dict[str, Any]) -> Tuple[List[Error], List[Error]]:
    errors: List[Error] = []
    warnings: List[Error] = []

    errors.extend(validate_top_level(doc))

    ids = collect_ids(doc)
    errors.extend(validate_cross_refs(doc, ids))
    warnings.extend(validate_lexicon_values(doc, lex))

    return errors, warnings


def main() -> None:
    if len(sys.argv) != 2:
        print("Usage: python3 battalion_schema_validator.py <path_to_json>")
        sys.exit(1)

    json_path = sys.argv[1]
    try:
        doc = load_json(json_path)
    except FileNotFoundError:
        print(f"ERROR: File not found: {json_path}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"ERROR: Failed to parse JSON: {e}")
        sys.exit(1)

    lex = load_lexicon()
    errors, warnings = validate_document(doc, lex)

    print(f"\nValidation results for {json_path}:")
    print(f"  Errors: {len(errors)}")
    print(f"  Warnings: {len(warnings)}\n")

    for code, path, msg in errors:
        print(f"[ERROR] {code} at {path}: {msg}")
    for code, path, msg in warnings:
        print(f"[WARN] {code} at {path}: {msg}")

    # Non-zero exit code only if there are errors.
    if errors:
        sys.exit(1)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
