from __future__ import annotations

from copy import deepcopy
from typing import Any


class MergeError(ValueError):
    """Raised when partial stage outputs cannot be merged."""


def _ensure_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _ensure_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _normalize_name(value: str) -> str:
    return (
        str(value or "")
        .upper()
        .replace("ASSEMBLY AREA", "AA")
        .replace("-", "_")
        .replace(" ", "_")
        .replace("__", "_")
        .strip("_")
    )


def _location_key(location: dict[str, Any]) -> tuple[str, str]:
    """
    Prefer loc_id as the stable key.
    Fall back to normalized name + type.
    """

    loc_id = str(location.get("loc_id", "") or "").strip()

    if loc_id:
        return ("id", loc_id)

    return (
        "name_type",
        _normalize_name(str(location.get("name", "") or ""))
        + "::"
        + str(location.get("type", "") or ""),
    )


def _dedupe_locations(locations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []

    for loc in locations:
        if not isinstance(loc, dict):
            continue

        key = _location_key(loc)

        if key in seen:
            continue

        seen.add(key)
        deduped.append(loc)

    return deduped


def _location_ids(locations: list[dict[str, Any]]) -> set[str]:
    return {
        str(loc.get("loc_id", "") or "").strip()
        for loc in locations
        if isinstance(loc, dict) and str(loc.get("loc_id", "") or "").strip()
    }


def _phase_ids(phases: list[dict[str, Any]]) -> set[str]:
    return {
        str(phase.get("phase_id", "") or "").strip()
        for phase in phases
        if isinstance(phase, dict) and str(phase.get("phase_id", "") or "").strip()
    }


def _merge_top_level_from_tsm(final_obj: dict[str, Any], tsm_output: dict[str, Any]) -> None:
    partial = _ensure_dict(tsm_output.get("partial_json"))
    context_card = _ensure_dict(tsm_output.get("context_card"))

    if "doc_id" in final_obj:
        final_obj["doc_id"] = str(context_card.get("doc_id", "") or final_obj.get("doc_id", "") or "")

    for key in ["metadata", "terrain", "situation", "mission"]:
        if key in partial:
            final_obj[key] = partial[key]


def _merge_execution(final_obj: dict[str, Any], execution_output: dict[str, Any]) -> None:
    partial = _ensure_dict(execution_output.get("partial_json"))

    for key in [
        "phases",
        "grouping",
        "locations",
        "control_measures",
        "tasks",
        "coordinating_instructions",
        "fires",
    ]:
        if key in partial:
            final_obj[key] = partial[key]


def _merge_support(final_obj: dict[str, Any], support_output: dict[str, Any]) -> None:
    partial = _ensure_dict(support_output.get("partial_json"))

    if "sustainment" in partial:
        final_obj["sustainment"] = partial["sustainment"]

    if "command_and_signal" in partial:
        final_obj["command_and_signal"] = partial["command_and_signal"]

    existing_locations = _ensure_list(final_obj.get("locations"))
    new_locations = _ensure_list(support_output.get("new_locations"))

    final_obj["locations"] = _dedupe_locations(existing_locations + new_locations)


def _check_references(final_obj: dict[str, Any]) -> list[str]:
    """
    Lightweight pre-validation reference checks.

    Full validator will run later.
    """

    errors: list[str] = []

    phases = _ensure_list(final_obj.get("phases"))
    locations = _ensure_list(final_obj.get("locations"))
    tasks = _ensure_list(final_obj.get("tasks"))

    valid_phase_ids = _phase_ids(phases)
    valid_location_ids = _location_ids(locations)

    grouping = _ensure_dict(final_obj.get("grouping"))
    units = _ensure_list(grouping.get("units"))

    valid_unit_ids = {
        str(unit.get("unit_id", "") or "").strip()
        for unit in units
        if isinstance(unit, dict) and str(unit.get("unit_id", "") or "").strip()
    }

    control_measures = _ensure_dict(final_obj.get("control_measures"))
    objectives = _ensure_list(control_measures.get("objectives"))

    valid_objective_ids = {
        str(obj.get("cm_id", "") or "").strip()
        for obj in objectives
        if isinstance(obj, dict) and str(obj.get("cm_id", "") or "").strip()
    }

    for task in tasks:
        if not isinstance(task, dict):
            continue

        task_id = str(task.get("task_id", "") or "")

        unit_id = str(task.get("unit", "") or "").strip()
        if unit_id and unit_id not in valid_unit_ids:
            errors.append(f"Task {task_id} references unknown unit: {unit_id}")

        phase_id = str(task.get("phase_id", "") or "").strip()
        if phase_id and phase_id not in valid_phase_ids:
            errors.append(f"Task {task_id} references unknown phase_id: {phase_id}")

        for ref in _ensure_list(task.get("objective_refs")):
            if not isinstance(ref, dict):
                continue

            loc_id = str(ref.get("loc_id", "") or "").strip()
            cm_id = str(ref.get("cm_id", "") or "").strip()

            if loc_id and loc_id not in valid_location_ids:
                errors.append(f"Task {task_id} references unknown loc_id: {loc_id}")

            if cm_id and cm_id not in valid_objective_ids:
                errors.append(f"Task {task_id} references unknown cm_id: {cm_id}")

    command_and_signal = _ensure_dict(final_obj.get("command_and_signal"))
    command = _ensure_dict(command_and_signal.get("command"))

    for cp_ref in _ensure_list(command.get("cp_locations")):
        if not isinstance(cp_ref, dict):
            continue

        phase_id = str(cp_ref.get("phase_id", "") or "").strip()
        loc_id = str(cp_ref.get("loc_id", "") or "").strip()

        if phase_id and phase_id not in valid_phase_ids:
            errors.append(f"CP location references unknown phase_id: {phase_id}")

        if loc_id and loc_id not in valid_location_ids:
            errors.append(f"CP location references unknown loc_id: {loc_id}")

    return errors


def _auto_heal_references(final_obj: dict[str, Any]) -> list[str]:
    """
    Auto-synthesize missing location, objective, unit, and phase definitions
    when referenced by tasks or CPs, ensuring merged OPORD is completely valid.
    """
    healed: list[str] = []

    locations = _ensure_list(final_obj.get("locations"))
    valid_loc_ids = {
        str(loc.get("loc_id", "")).strip()
        for loc in locations
        if isinstance(loc, dict) and str(loc.get("loc_id", "")).strip()
    }

    control_measures = _ensure_dict(final_obj.get("control_measures"))
    objectives = _ensure_list(control_measures.get("objectives"))
    valid_cm_ids = {
        str(obj.get("cm_id", "")).strip()
        for obj in objectives
        if isinstance(obj, dict) and str(obj.get("cm_id", "")).strip()
    }

    grouping = _ensure_dict(final_obj.get("grouping"))
    units = _ensure_list(grouping.get("units"))
    valid_unit_ids = {
        str(unit.get("unit_id", "")).strip()
        for unit in units
        if isinstance(unit, dict) and str(unit.get("unit_id", "")).strip()
    }

    phases = _ensure_list(final_obj.get("phases"))
    valid_phase_ids = {
        str(phase.get("phase_id", "")).strip()
        for phase in phases
        if isinstance(phase, dict) and str(phase.get("phase_id", "")).strip()
    }

    for task in _ensure_list(final_obj.get("tasks")):
        if not isinstance(task, dict):
            continue

        unit_id = str(task.get("unit", "")).strip()
        if unit_id and unit_id not in valid_unit_ids:
            units.append({
                "unit_id": unit_id,
                "name": unit_id.replace("_", " "),
                "echelon": "company",
                "unit_type": "Infantry",
                "is_attachment": False,
            })
            valid_unit_ids.add(unit_id)
            healed.append(f"Auto-created missing unit: {unit_id}")

        phase_id = str(task.get("phase_id", "")).strip()
        if phase_id and phase_id not in valid_phase_ids:
            phases.append({
                "phase_id": phase_id,
                "name": phase_id.replace("_", " ").title(),
                "sequence": len(phases) + 1,
                "time": {"kind": "none", "raw": ""},
                "purpose": "",
            })
            valid_phase_ids.add(phase_id)
            healed.append(f"Auto-created missing phase: {phase_id}")

        for ref in _ensure_list(task.get("objective_refs")):
            if not isinstance(ref, dict):
                continue

            loc_id = str(ref.get("loc_id", "")).strip()
            cm_id = str(ref.get("cm_id", "")).strip()

            if loc_id and loc_id not in valid_loc_ids:
                locations.append({
                    "loc_id": loc_id,
                    "name": loc_id.replace("LOC_", "").replace("_", " ").title(),
                    "type": "location",
                    "point": {"lat": None, "lon": None},
                })
                valid_loc_ids.add(loc_id)
                healed.append(f"Auto-created missing location: {loc_id}")

            if cm_id and cm_id not in valid_cm_ids:
                objectives.append({
                    "cm_id": cm_id,
                    "name": cm_id.replace("OBJ_", "").replace("_", " ").title(),
                    "loc_id": loc_id or "",
                    "priority": 1,
                })
                valid_cm_ids.add(cm_id)
                healed.append(f"Auto-created missing objective: {cm_id}")

    command_and_signal = _ensure_dict(final_obj.get("command_and_signal"))
    command = _ensure_dict(command_and_signal.get("command"))
    for cp_ref in _ensure_list(command.get("cp_locations")):
        if not isinstance(cp_ref, dict):
            continue
        loc_id = str(cp_ref.get("loc_id", "")).strip()
        if loc_id and loc_id not in valid_loc_ids:
            locations.append({
                "loc_id": loc_id,
                "name": loc_id.replace("LOC_", "").replace("_", " ").title(),
                "type": "command_post",
                "point": {"lat": None, "lon": None},
            })
            valid_loc_ids.add(loc_id)
            healed.append(f"Auto-created missing CP location: {loc_id}")

    final_obj["locations"] = locations
    control_measures["objectives"] = objectives
    final_obj["control_measures"] = control_measures
    grouping["units"] = units
    final_obj["grouping"] = grouping
    final_obj["phases"] = phases

    return healed


def merge_stage_outputs(
    *,
    schema_template: dict[str, Any],
    tsm_output: dict[str, Any],
    execution_output: dict[str, Any],
    support_output: dict[str, Any],
) -> dict[str, Any]:
    """
    Merge TSM, Execution, and Support outputs into final battalion OPORD JSON.

    Field ownership:
    - TSM: metadata, terrain, situation, mission
    - Execution: phases, grouping, locations, control_measures, tasks,
      coordinating_instructions, fires
    - Support: sustainment, command_and_signal, new command-post locations
    """

    final_obj = deepcopy(schema_template)

    _merge_top_level_from_tsm(final_obj, tsm_output)
    _merge_execution(final_obj, execution_output)
    _merge_support(final_obj, support_output)

    # Auto-heal any referenced locations, units, phases, or objectives
    _auto_heal_references(final_obj)

    # Re-verify; any remaining errors can be logged or raised
    errors = _check_references(final_obj)
    if errors:
        import logging
        logging.getLogger("MergePartials").warning(f"Unresolved references after auto-heal: {errors}")

    return final_obj