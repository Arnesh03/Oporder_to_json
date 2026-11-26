"""
Stage 6 — Normalize.

Walks a (still un-validated) extracted table value and:
  - reformats DTG-typed fields into the canonical DDHHMMZMONYY form
    (schema/codebooks/timing_codes.json), leaving relative markers
    (H-hour, D-day, on order, ...) untouched rather than fabricating a date;
  - resolves unit-typed fields to canonical names via
    stores/orbat_registry.json, marking anything unresolved as
    "UNRESOLVED: <raw text>" so validity_gates.py gate 4 can catch it
    (never silently drops or guesses a unit name).

Field names are verbatim from oodb_schema_v2.0.json / Json_1_OODB.pdf. One
field name collision needs table-awareness: Grouping.DTG is explicitly typed
String in the doctrine PDF (unlike every other "DTG"-named field, and unlike
Grouping's own FromDTG/ToDTG), so it is deliberately excluded from DTG
normalization — see the `table_name` handling below.

Returns the normalized value plus a list of warnings for fields it could
not confidently normalize — those warnings feed straight into the gate
retry/flag logic in pipeline/validity_gates.py.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .entity_pass import EntityRegistry

REPO_ROOT = Path(__file__).resolve().parent.parent.parent if (Path(__file__).resolve().parent.parent.parent / "schema").exists() else Path(__file__).resolve().parent.parent
TIMING_CODES_PATH = REPO_ROOT / "schema" / "codebooks" / "timing_codes.json"
CODEBOOKS_DIR = REPO_ROOT / "schema" / "codebooks"

DTG_FIELD_NAMES = {"DTG", "FromDTG", "ToDTG"}
UNIT_FIELD_NAMES = {"UnitName", "TaskedUnit", "GroupedTo", "Grouped Unit", "HQName", "RelatedTo", "Related from"}

# field_name -> {code_str: label}, built from schema/codebooks/*_codes.json's
# known_codes (the only codes doctrine actually confirms a number for).
_INT_CODEBOOK_FILES = {
    "Task": "task_codes.json",
    "RelatedToPuropse": "related_to_purpose_codes.json",
    "Duration": "duration_codes.json",
}
INT_CODE_FIELD_NAMES: dict[str, dict[str, str]] = {
    field_name: json.loads((CODEBOOKS_DIR / filename).read_text()).get("known_codes", {})
    for field_name, filename in _INT_CODEBOOK_FILES.items()
}

_CANONICAL_DTG_RE = re.compile(r"^[0-9]{6}Z[A-Z]{3}[0-9]{2}$")
_LOOSE_DTG_RE = re.compile(
    r"^\s*(?P<day>\d{1,2})\s*[- ]?\s*(?P<hour>\d{2})(?P<minute>\d{2})\s*H?\s*(?P<tz>Z|[A-Z])?\s*"
    r"(?P<month>[A-Za-z]{3,})\s*(?P<year>\d{2,4})\s*$"
)
# Whole-string relative-marker patterns only (an absolute DTG's trailing "H"
# hour-suffix, e.g. "1400H", must never be mistaken for the H-hour marker).
_RELATIVE_DTG_RES = [
    re.compile(r"^H[+-]\s*\d*$", re.IGNORECASE),
    re.compile(r"^D[+-]\s*\d*$", re.IGNORECASE),
    re.compile(r"^H[\s-]?HOUR$", re.IGNORECASE),
    re.compile(r"^D[\s-]?DAY$", re.IGNORECASE),
    re.compile(r"^ON\s+ORDER$", re.IGNORECASE),
]


def is_dtg_field(table_name: str, field_name: str) -> bool:
    if field_name not in DTG_FIELD_NAMES:
        return False
    if table_name == "Grouping" and field_name == "DTG":
        return False  # doctrine types this one String, not DTG — see module docstring
    return True


class Normalizer:
    def __init__(self, registry: EntityRegistry | None = None) -> None:
        self.registry = registry or EntityRegistry()
        self.timing = json.loads(TIMING_CODES_PATH.read_text())
        self._month_abbrevs = set(self.timing["month_abbreviations"])

    def normalize_dtg(self, raw: str | None) -> tuple[str | None, str | None]:
        """Returns (normalized_value, warning_or_None)."""
        if raw is None:
            return None, None
        raw_stripped = raw.strip()
        if not raw_stripped:
            return None, None
        if _CANONICAL_DTG_RE.match(raw_stripped):
            return raw_stripped, None

        if any(p.match(raw_stripped) for p in _RELATIVE_DTG_RES):
            return raw_stripped, f"DTG '{raw}' is a relative marker, left unresolved for gate 5"

        m = _LOOSE_DTG_RE.match(raw_stripped)
        if m:
            month = m.group("month")[:3].upper()
            if month in self._month_abbrevs:
                year = m.group("year")
                year = year[-2:] if len(year) > 2 else year.zfill(2)
                canonical = f"{int(m.group('day')):02d}{m.group('hour')}{m.group('minute')}Z{month}{year}"
                return canonical, None

        return raw_stripped, f"DTG '{raw}' could not be reformatted to canonical pattern"

    def normalize_unit(self, raw: str | None) -> tuple[str | None, str | None]:
        if raw is None:
            return None, None
        raw_stripped = raw.strip()
        if not raw_stripped:
            return None, None
        if raw_stripped.startswith("UNRESOLVED:"):
            return raw_stripped, f"unit '{raw_stripped}' already flagged unresolved upstream"
        for u in self.registry.orbat["units"]:
            if raw_stripped.lower() == u["unitRef"].lower():
                return u["unitRef"], None
        resolved = self.registry._alias_to_unit_ref.get(raw_stripped.lower())
        if resolved:
            return resolved, None
        return f"UNRESOLVED: {raw_stripped}", f"unit '{raw}' not found in orbat_registry.json"

    def normalize_table_value(self, table_name: str, value: Any) -> tuple[Any, list[str]]:
        warnings: list[str] = []

        def walk(node: Any, key_hint: str | None = None) -> Any:
            if isinstance(node, dict):
                return {k: walk(v, k) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(item, key_hint) for item in node]
            if isinstance(node, str):
                # the model sometimes copies the "[3(a)]" node-id label used to
                # mark source lines in the prompt straight into a content field
                # (not just sourceNode-style fields) - strip it before anything else.
                node = re.sub(r"^\[[A-Za-z0-9()]+\]\s*", "", node)
                if key_hint and is_dtg_field(table_name, key_hint):
                    val, warn = self.normalize_dtg(node)
                    if warn:
                        warnings.append(warn)
                    return val
                if key_hint in UNIT_FIELD_NAMES:
                    val, warn = self.normalize_unit(node)
                    if warn:
                        warnings.append(warn)
                    return val
                return node
            return node

        normalized = walk(value)
        return normalized, warnings


if __name__ == "__main__":
    n = Normalizer()
    print(n.normalize_dtg("15 1400H Sep 26"))
    print(n.normalize_dtg("151400ZSEP26"))
    print(n.normalize_dtg("H-HOUR"))
    print(n.normalize_unit("3 Bn"))
    print(n.normalize_unit("6 Para Bn"))
