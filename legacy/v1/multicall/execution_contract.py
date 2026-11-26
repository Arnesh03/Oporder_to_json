from __future__ import annotations

from copy import deepcopy
from typing import Any


class ExecutionOutputError(ValueError):
    """Raised when the Execution extractor output does not follow the expected contract."""


EXECUTION_PARTIAL_REQUIRED_KEYS = {
    "phases",
    "grouping",
    "locations",
    "control_measures",
    "tasks",
    "coordinating_instructions",
    "fires",
}


REGISTRY_REQUIRED_KEYS = {
    "phase_id_map",
    "unit_id_map",
    "location_id_map",
    "objective_id_map",
}


def empty_execution_partial() -> dict[str, Any]:
    return {
        "phases": [],
        "grouping": {
            "units": [],
            "relations": [],
        },
        "locations": [],
        "control_measures": {
            "boundaries": [],
            "phase_lines": [],
            "objectives": [],
            "other": [],
        },
        "tasks": [],
        "coordinating_instructions": {
            "codewords": [],
            "rules_of_engagement": "",
            "safety": "",
            "movement_control": "",
            "other": [],
        },
        "fires": {
            "fire_support_coordination_measures": [],
            "priority_of_fires": "",
            "fires_tasks": [],
        },
    }


def empty_execution_registry() -> dict[str, Any]:
    return {
        "phase_id_map": {},
        "unit_id_map": {},
        "location_id_map": {},
        "objective_id_map": {},
    }


def expected_execution_output_contract() -> dict[str, Any]:
    return {
        "partial_json": empty_execution_partial(),
        "registry": empty_execution_registry(),
    }


def _ensure_list(value: Any) -> list:
    if value is None:
        return []

    if isinstance(value, list):
        return value

    return [value]


def _ensure_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value

    return {}


def _coerce_container(value: Any, default: Any) -> Any:
    """Put a required Execution key back into the container type the contract expects.

    Small local models get the shape of a key wrong often enough to matter: they answer
    coordinating_instructions as a list of sentences, or control_measures as a single string.
    Normalisation downstream already handles exactly this with _ensure_dict/_ensure_list, but
    validation runs first and used to abort the whole run — discarding three completed model
    calls over a container type that the next function would have fixed anyway.

    Nothing is invented and nothing is dropped: whatever the model wrote is carried into the
    expected container's free-text "other" slot, where the merger treats it as unstructured
    content rather than as a field it never filled in.
    """
    if isinstance(default, list):
        return _ensure_list(value)

    if not isinstance(default, dict) or isinstance(value, dict):
        return value

    # A dict-valued key answered as a list or a scalar: keep the content under "other" when
    # the contract has that slot, so the text still reaches the merge.
    salvaged = deepcopy(default)
    if "other" in salvaged and isinstance(salvaged["other"], list):
        salvaged["other"] = _ensure_list(value)
    return salvaged


def coerce_execution_raw(raw: Any) -> dict[str, Any]:
    """
    Leniently coerce raw LLM output into {"partial_json": ..., "registry": ...} format.
    Handles models that return top-level execution keys or omit wrapper keys.
    """
    if not isinstance(raw, dict):
        return raw

    # Check for common outer wrapper keys
    for wrapper in ("execution", "response", "output", "data"):
        if wrapper in raw and isinstance(raw[wrapper], dict) and "partial_json" not in raw:
            raw = deepcopy(raw[wrapper])
            break

    # If partial_json is missing, but execution keys are present at top level:
    if "partial_json" not in raw:
        partial_keys = EXECUTION_PARTIAL_REQUIRED_KEYS.intersection(raw.keys())
        if partial_keys or "phases" in raw or "tasks" in raw:
            registry = raw.get("registry") if isinstance(raw.get("registry"), dict) else empty_execution_registry()
            partial = {k: v for k, v in raw.items() if k != "registry"}
            raw = {
                "partial_json": partial,
                "registry": registry,
            }
        else:
            raw = {
                "partial_json": deepcopy(empty_execution_partial()),
                "registry": raw.get("registry", empty_execution_registry()),
            }

    # Ensure registry exists and is a dict
    if "registry" not in raw or not isinstance(raw.get("registry"), dict):
        raw["registry"] = empty_execution_registry()
    else:
        reg = raw["registry"]
        for rk in REGISTRY_REQUIRED_KEYS:
            if rk not in reg or not isinstance(reg[rk], dict):
                reg[rk] = {}

    # Ensure partial_json has all required keys defaulted if omitted
    if isinstance(raw.get("partial_json"), dict):
        partial = raw["partial_json"]
        empty = empty_execution_partial()
        for pk, default_val in empty.items():
            if pk not in partial or partial[pk] is None:
                partial[pk] = deepcopy(default_val)
            else:
                partial[pk] = _coerce_container(partial[pk], default_val)
    else:
        raw["partial_json"] = empty_execution_partial()

    return raw


def normalize_execution_output(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize Execution extractor output into the expected internal shape.

    This is not final semantic validation. It only ensures the segment-level
    contract is structurally usable before merging.
    """

    raw = coerce_execution_raw(raw)

    if not isinstance(raw, dict):
        raise ExecutionOutputError("Execution output must be a JSON object.")

    if "partial_json" not in raw:
        raise ExecutionOutputError("Execution output missing required key: partial_json")

    if "registry" not in raw:
        raise ExecutionOutputError("Execution output missing required key: registry")

    partial_raw = raw["partial_json"]

    if not isinstance(partial_raw, dict):
        raise ExecutionOutputError("Execution partial_json must be a JSON object.")

    registry_raw = raw["registry"]

    if not isinstance(registry_raw, dict):
        raise ExecutionOutputError("Execution registry must be a JSON object.")

    normalized_partial = deepcopy(empty_execution_partial())

    for key in EXECUTION_PARTIAL_REQUIRED_KEYS:
        if key in partial_raw:
            normalized_partial[key] = partial_raw[key]

    normalized_partial["phases"] = _ensure_list(normalized_partial.get("phases"))
    normalized_partial["locations"] = _ensure_list(normalized_partial.get("locations"))
    normalized_partial["tasks"] = _ensure_list(normalized_partial.get("tasks"))

    grouping = _ensure_dict(normalized_partial.get("grouping"))
    normalized_partial["grouping"] = {
        "units": _ensure_list(grouping.get("units")),
        "relations": _ensure_list(grouping.get("relations")),
    }

    cm = _ensure_dict(normalized_partial.get("control_measures"))
    normalized_partial["control_measures"] = {
        "boundaries": _ensure_list(cm.get("boundaries")),
        "phase_lines": _ensure_list(cm.get("phase_lines")),
        "objectives": _ensure_list(cm.get("objectives")),
        "other": _ensure_list(cm.get("other")),
    }

    ci = _ensure_dict(normalized_partial.get("coordinating_instructions"))
    normalized_partial["coordinating_instructions"] = {
        "codewords": _ensure_list(ci.get("codewords")),
        "rules_of_engagement": str(ci.get("rules_of_engagement", "") or ""),
        "safety": str(ci.get("safety", "") or ""),
        "movement_control": str(ci.get("movement_control", "") or ""),
        "other": _ensure_list(ci.get("other")),
    }

    fires = _ensure_dict(normalized_partial.get("fires"))
    normalized_partial["fires"] = {
        "fire_support_coordination_measures": _ensure_list(
            fires.get("fire_support_coordination_measures")
        ),
        "priority_of_fires": str(fires.get("priority_of_fires", "") or ""),
        "fires_tasks": _ensure_list(fires.get("fires_tasks")),
    }

    normalized_registry = deepcopy(empty_execution_registry())

    for key in REGISTRY_REQUIRED_KEYS:
        value = registry_raw.get(key, {})

        if isinstance(value, dict):
            normalized_registry[key] = {
                str(k): str(v)
                for k, v in value.items()
            }
        else:
            normalized_registry[key] = {}

    return {
        "partial_json": normalized_partial,
        "registry": normalized_registry,
    }


def validate_execution_output(raw: dict[str, Any]) -> list[str]:
    """
    Lightweight contract validation for Execution output.

    Full shape + semantic validation will happen after final merging.
    """

    raw = coerce_execution_raw(raw)

    errors: list[str] = []

    if not isinstance(raw, dict):
        return ["Execution output must be a JSON object."]

    if "partial_json" not in raw:
        errors.append("Execution output missing required key: partial_json")
    elif not isinstance(raw["partial_json"], dict):
        errors.append("Execution partial_json must be a JSON object.")
    else:
        partial = raw["partial_json"]
        missing = sorted(EXECUTION_PARTIAL_REQUIRED_KEYS - set(partial.keys()))

        if missing:
            errors.append(f"Execution partial_json missing required keys: {missing}")

        if "phases" in partial and not isinstance(partial["phases"], list):
            errors.append("Execution partial_json.phases must be a list.")

        if "locations" in partial and not isinstance(partial["locations"], list):
            errors.append("Execution partial_json.locations must be a list.")

        if "tasks" in partial and not isinstance(partial["tasks"], list):
            errors.append("Execution partial_json.tasks must be a list.")

        if "grouping" in partial and not isinstance(partial["grouping"], dict):
            errors.append("Execution partial_json.grouping must be an object.")

        if "control_measures" in partial and not isinstance(partial["control_measures"], dict):
            errors.append("Execution partial_json.control_measures must be an object.")

        if "coordinating_instructions" in partial and not isinstance(partial["coordinating_instructions"], dict):
            errors.append("Execution partial_json.coordinating_instructions must be an object.")

        if "fires" in partial and not isinstance(partial["fires"], dict):
            errors.append("Execution partial_json.fires must be an object.")

    if "registry" not in raw:
        errors.append("Execution output missing required key: registry")
    elif not isinstance(raw["registry"], dict):
        errors.append("Execution registry must be a JSON object.")
    else:
        registry = raw["registry"]
        missing = sorted(REGISTRY_REQUIRED_KEYS - set(registry.keys()))

        if missing:
            errors.append(f"Execution registry missing required keys: {missing}")

        for key in REGISTRY_REQUIRED_KEYS:
            if key in registry and not isinstance(registry[key], dict):
                errors.append(f"Execution registry.{key} must be an object/map.")

    return errors