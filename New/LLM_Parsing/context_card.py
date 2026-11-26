from __future__ import annotations

from dataclasses import dataclass, asdict
from copy import deepcopy
from typing import Any


class ContextCardError(ValueError):
    """Raised when the internal TSM context card is missing or malformed."""


class TsmOutputError(ValueError):
    """Raised when the TSM extractor output does not follow the expected contract."""


@dataclass
class ContextCard:
    """
    Compact internal context passed from the TSM extractor to later stages.

    This is NOT part of the final OPORD JSON schema.
    It is an internal helper object for the multi-call pipeline.
    """

    doc_id: str = ""
    operation_name: str = ""
    issuing_hq: str = ""
    issuing_unit_id: str = ""
    higher_unit: str = ""
    time_zone: str = ""

    mission_summary: str = ""
    mission_deadline_raw: str = ""
    mission_deadline_iso: str = ""

    higher_intent_summary: str = ""
    enemy_summary: str = ""
    friendly_summary: str = ""
    constraints_summary: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)

        if data["constraints_summary"] is None:
            data["constraints_summary"] = []

        return data


TSM_PARTIAL_REQUIRED_KEYS = {
    "metadata",
    "terrain",
    "situation",
    "mission",
}


CONTEXT_CARD_REQUIRED_KEYS = {
    "doc_id",
    "operation_name",
    "issuing_hq",
    "issuing_unit_id",
    "higher_unit",
    "time_zone",
    "mission_summary",
    "mission_deadline_raw",
    "mission_deadline_iso",
    "higher_intent_summary",
    "enemy_summary",
    "friendly_summary",
    "constraints_summary",
}


def empty_context_card() -> dict[str, Any]:
    """Return an empty context card with all required fields present."""

    return ContextCard(constraints_summary=[]).to_dict()


def normalize_context_card(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize a model-produced context card.

    Ensures:
    - all required keys exist
    - string fields are strings
    - constraints_summary is always a list[str]
    """

    if not isinstance(raw, dict):
        raise ContextCardError("context_card must be a JSON object.")

    normalized = empty_context_card()

    for key in CONTEXT_CARD_REQUIRED_KEYS:
        if key in raw:
            normalized[key] = raw[key]

    for key, value in list(normalized.items()):
        if key == "constraints_summary":
            if value is None:
                normalized[key] = []
            elif isinstance(value, str):
                normalized[key] = [value]
            elif isinstance(value, list):
                normalized[key] = [str(item) for item in value if str(item).strip()]
            else:
                normalized[key] = [str(value)]
        else:
            normalized[key] = "" if value is None else str(value).strip()

    return normalized


def validate_context_card(card: dict[str, Any]) -> list[str]:
    """
    Return a list of context-card errors.

    This function does not raise by itself so it can be used in reports.
    """

    errors: list[str] = []

    if not isinstance(card, dict):
        return ["context_card must be a JSON object."]

    missing = sorted(CONTEXT_CARD_REQUIRED_KEYS - set(card.keys()))

    if missing:
        errors.append(f"context_card missing required keys: {missing}")

    if "constraints_summary" in card and not isinstance(card["constraints_summary"], list):
        errors.append("context_card.constraints_summary must be a list.")

    for key in CONTEXT_CARD_REQUIRED_KEYS:
        if key == "constraints_summary":
            continue

        if key in card and not isinstance(card[key], str):
            errors.append(f"context_card.{key} must be a string.")

    return errors


def expected_tsm_output_contract() -> dict[str, Any]:
    """
    Return the expected outer contract for the TSM extractor.

    This is useful for prompt building and tests.
    """

    return {
        "partial_json": {
            "metadata": {},
            "terrain": {},
            "situation": {},
            "mission": {},
        },
        "context_card": empty_context_card(),
    }


def coerce_tsm_raw(raw: Any) -> dict[str, Any]:
    """
    Leniently coerce raw LLM output into {"partial_json": ..., "context_card": ...} format.
    Handles models that return top-level metadata/situation/mission or omit wrapper keys.
    """
    if not isinstance(raw, dict):
        return raw

    for wrapper in ("tsm", "response", "output", "data"):
        if wrapper in raw and isinstance(raw[wrapper], dict) and "partial_json" not in raw:
            raw = deepcopy(raw[wrapper])
            break

    if "partial_json" not in raw:
        partial_keys = TSM_PARTIAL_REQUIRED_KEYS.intersection(raw.keys())
        if partial_keys or any(k in raw for k in ("metadata", "terrain", "situation", "mission")):
            context_card = raw.get("context_card") if isinstance(raw.get("context_card"), dict) else empty_context_card()
            partial = {k: v for k, v in raw.items() if k != "context_card"}
            raw = {
                "partial_json": partial,
                "context_card": context_card,
            }
        else:
            raw = {
                "partial_json": {
                    "metadata": {},
                    "terrain": {},
                    "situation": {},
                    "mission": {},
                },
                "context_card": raw.get("context_card", empty_context_card()),
            }

    if "context_card" not in raw or not isinstance(raw.get("context_card"), dict):
        raw["context_card"] = empty_context_card()
    else:
        card = raw["context_card"]
        for ck in CONTEXT_CARD_REQUIRED_KEYS:
            if ck not in card or card[ck] is None:
                card[ck] = [] if ck == "constraints_summary" else ""

    if isinstance(raw.get("partial_json"), dict):
        partial = raw["partial_json"]
        for pk in TSM_PARTIAL_REQUIRED_KEYS:
            if pk not in partial or partial[pk] is None or not isinstance(partial[pk], dict):
                partial[pk] = {}
    else:
        raw["partial_json"] = {
            "metadata": {},
            "terrain": {},
            "situation": {},
            "mission": {},
        }

    return raw


def normalize_tsm_output(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Normalize the first-stage LLM output.

    Expected input:
    {
      "partial_json": {
        "metadata": {...},
        "terrain": {...},
        "situation": {...},
        "mission": {...}
      },
      "context_card": {...}
    }

    Output has the same shape, with missing context card fields filled.
    """

    raw = coerce_tsm_raw(raw)

    if not isinstance(raw, dict):
        raise TsmOutputError("TSM output must be a JSON object.")

    if "partial_json" not in raw:
        raise TsmOutputError("TSM output missing required key: partial_json")

    if "context_card" not in raw:
        raise TsmOutputError("TSM output missing required key: context_card")

    partial_json = raw["partial_json"]

    if not isinstance(partial_json, dict):
        raise TsmOutputError("TSM output partial_json must be a JSON object.")

    missing_partial_keys = sorted(TSM_PARTIAL_REQUIRED_KEYS - set(partial_json.keys()))

    if missing_partial_keys:
        raise TsmOutputError(
            "TSM partial_json missing required keys: "
            + ", ".join(missing_partial_keys)
        )

    normalized_partial = {
        "metadata": partial_json.get("metadata") or {},
        "terrain": partial_json.get("terrain") or {},
        "situation": partial_json.get("situation") or {},
        "mission": partial_json.get("mission") or {},
    }

    for key, value in normalized_partial.items():
        if not isinstance(value, dict):
            raise TsmOutputError(f"TSM partial_json.{key} must be a JSON object.")

    normalized_context_card = normalize_context_card(raw["context_card"])

    return {
        "partial_json": normalized_partial,
        "context_card": normalized_context_card,
    }


def validate_tsm_output(raw: dict[str, Any]) -> list[str]:
    """
    Return a list of validation errors for the TSM extractor output.

    This is intentionally lightweight.
    Full final-schema validation happens after merging.
    """

    raw = coerce_tsm_raw(raw)

    errors: list[str] = []

    if not isinstance(raw, dict):
        return ["TSM output must be a JSON object."]

    if "partial_json" not in raw:
        errors.append("TSM output missing required key: partial_json")
    elif not isinstance(raw["partial_json"], dict):
        errors.append("TSM output partial_json must be a JSON object.")
    else:
        partial_json = raw["partial_json"]
        missing = sorted(TSM_PARTIAL_REQUIRED_KEYS - set(partial_json.keys()))

        if missing:
            errors.append(f"TSM partial_json missing required keys: {missing}")

        for key in TSM_PARTIAL_REQUIRED_KEYS:
            if key in partial_json and not isinstance(partial_json[key], dict):
                errors.append(f"TSM partial_json.{key} must be a JSON object.")

    if "context_card" not in raw:
        errors.append("TSM output missing required key: context_card")
    else:
        errors.extend(validate_context_card(raw["context_card"]))

    return errors