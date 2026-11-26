from __future__ import annotations

from copy import deepcopy
from typing import Any


class SupportOutputError(ValueError):
    """Raised when the Support/Command extractor output does not follow the expected contract."""


SUPPORT_PARTIAL_REQUIRED_KEYS = {
    "sustainment",
    "command_and_signal",
}


def empty_support_partial() -> dict[str, Any]:
    return {
        "sustainment": {
            "text": "",
            "logistics": "",
            "medical": "",
            "recovery": "",
            "resupply": "",
        },
        "command_and_signal": {
            "command": {
                "commander": "",
                "succession": [],
                "cp_locations": [],
            },
            "signal": {
                "nets": [],
                "time_zone": "",
                "pace_plan": "",
            },
        },
    }


def expected_support_output_contract() -> dict[str, Any]:
    return {
        "partial_json": empty_support_partial(),
        "new_locations": [],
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


def coerce_support_raw(raw: Any) -> dict[str, Any]:
    """
    Leniently coerce raw LLM output into {"partial_json": ..., "new_locations": ...} format.
    Handles models that return top-level support keys or omit wrapper keys.
    """
    if not isinstance(raw, dict):
        return raw

    # Check for common outer wrapper keys
    for wrapper in ("support", "command_and_support", "response", "output", "data"):
        if wrapper in raw and isinstance(raw[wrapper], dict) and "partial_json" not in raw:
            raw = deepcopy(raw[wrapper])
            break

    if "partial_json" not in raw:
        partial_keys = SUPPORT_PARTIAL_REQUIRED_KEYS.intersection(raw.keys())
        if partial_keys or "sustainment" in raw or "command_and_signal" in raw:
            new_locations = raw.get("new_locations") if isinstance(raw.get("new_locations"), list) else []
            partial = {k: v for k, v in raw.items() if k != "new_locations"}
            raw = {
                "partial_json": partial,
                "new_locations": new_locations,
            }
        else:
            raw = {
                "partial_json": deepcopy(empty_support_partial()),
                "new_locations": raw.get("new_locations", []),
            }

    if "new_locations" not in raw or not isinstance(raw.get("new_locations"), list):
        raw["new_locations"] = []

    if isinstance(raw.get("partial_json"), dict):
        partial = raw["partial_json"]
        empty = empty_support_partial()
        for pk, default_val in empty.items():
            if pk not in partial or partial[pk] is None:
                partial[pk] = deepcopy(default_val)
    else:
        raw["partial_json"] = empty_support_partial()

    return raw


def normalize_support_output(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize Support/Command extractor output into the expected internal shape.

    This is segment-level normalization only.
    Full validation happens after final merge.
    """

    raw = coerce_support_raw(raw)

    if not isinstance(raw, dict):
        raise SupportOutputError("Support output must be a JSON object.")

    if "partial_json" not in raw:
        raise SupportOutputError("Support output missing required key: partial_json")

    if "new_locations" not in raw:
        raise SupportOutputError("Support output missing required key: new_locations")

    partial_raw = raw["partial_json"]

    if not isinstance(partial_raw, dict):
        raise SupportOutputError("Support partial_json must be a JSON object.")

    normalized_partial = deepcopy(empty_support_partial())

    sustainment = _ensure_dict(partial_raw.get("sustainment"))
    normalized_partial["sustainment"] = {
        "text": str(sustainment.get("text", "") or ""),
        "logistics": str(sustainment.get("logistics", "") or ""),
        "medical": str(sustainment.get("medical", "") or ""),
        "recovery": str(sustainment.get("recovery", "") or ""),
        "resupply": str(sustainment.get("resupply", "") or ""),
    }

    command_and_signal = _ensure_dict(partial_raw.get("command_and_signal"))
    command = _ensure_dict(command_and_signal.get("command"))
    signal = _ensure_dict(command_and_signal.get("signal"))

    normalized_partial["command_and_signal"] = {
        "command": {
            "commander": str(command.get("commander", "") or ""),
            "succession": _ensure_list(command.get("succession")),
            "cp_locations": _ensure_list(command.get("cp_locations")),
        },
        "signal": {
            "nets": _ensure_list(signal.get("nets")),
            "time_zone": str(signal.get("time_zone", "") or ""),
            "pace_plan": str(signal.get("pace_plan", "") or ""),
        },
    }

    new_locations = _ensure_list(raw.get("new_locations"))

    normalized_locations = []

    for loc in new_locations:
        if not isinstance(loc, dict):
            continue

        point = _ensure_dict(loc.get("point"))

        normalized_locations.append(
            {
                "loc_id": str(loc.get("loc_id", "") or ""),
                "name": str(loc.get("name", "") or ""),
                "type": str(loc.get("type", "") or ""),
                "grid": str(loc.get("grid", "") or ""),
                "point": {
                    "lat": point.get("lat", None),
                    "lon": point.get("lon", None),
                },
                "geometry_wkt": str(loc.get("geometry_wkt", "") or ""),
            }
        )

    return {
        "partial_json": normalized_partial,
        "new_locations": normalized_locations,
    }


def validate_support_output(raw: dict[str, Any]) -> list[str]:
    """
    Lightweight contract validation for Support/Command output.
    """

    raw = coerce_support_raw(raw)

    errors: list[str] = []

    if not isinstance(raw, dict):
        return ["Support output must be a JSON object."]

    if "partial_json" not in raw:
        errors.append("Support output missing required key: partial_json")
    elif not isinstance(raw["partial_json"], dict):
        errors.append("Support partial_json must be a JSON object.")
    else:
        partial = raw["partial_json"]
        missing = sorted(SUPPORT_PARTIAL_REQUIRED_KEYS - set(partial.keys()))

        if missing:
            errors.append(f"Support partial_json missing required keys: {missing}")

        if "sustainment" in partial and not isinstance(partial["sustainment"], dict):
            errors.append("Support partial_json.sustainment must be an object.")

        if "command_and_signal" in partial and not isinstance(partial["command_and_signal"], dict):
            errors.append("Support partial_json.command_and_signal must be an object.")

    if "new_locations" not in raw:
        errors.append("Support output missing required key: new_locations")
    elif not isinstance(raw["new_locations"], list):
        errors.append("Support new_locations must be a list.")

    return errors