"""
Stage 3 — Entity pass, plus the 4a/4b path split.

Resolves raw unit mentions against stores/orbat_registry.json (with alias
matching from schema/codebooks/unit_codes.json), resolves place mentions
against stores/gazetteer.json, and detects which trigger keywords
(schema/codebooks/task_codes.json) are present in each node so the
Tasking/Grouping/PrelimOps tables can be routed down the trigger path (4a)
while MetaData/SitInfo/PhaseInfo/OwnSitInfo/Areas/Comd&Electr stay on the
section path (4b), per IMPLEMENTATION_PLAN.md's pipeline diagram.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .segment import Node

REPO_ROOT = Path(__file__).resolve().parent.parent.parent if (Path(__file__).resolve().parent.parent.parent / "schema").exists() else Path(__file__).resolve().parent.parent
ORBAT_PATH = REPO_ROOT / "stores" / "orbat_registry.json"
GAZETTEER_PATH = REPO_ROOT / "stores" / "gazetteer.json"
UNIT_CODES_PATH = REPO_ROOT / "schema" / "codebooks" / "unit_codes.json"
TASK_CODES_PATH = REPO_ROOT / "schema" / "codebooks" / "task_codes.json"

TRIGGER_TABLES = {"Tasking", "Grouping", "PrelimOpsInfo"}
SECTION_TABLES = {"MetaData", "SitInfo", "Phase Info", "OwnSitInfo", "Area Defining", "UnitData", "Comd&Electr"}

TABLE_TO_TRIGGER_TYPE = {
    "Tasking": "tasking",
    "Grouping": "grouping",
    "PrelimOpsInfo": "prelim_ops",
}


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text())


@dataclass
class Entities:
    units: list[str] = field(default_factory=list)       # resolved unitRefs (or "UNRESOLVED: raw")
    places: list[str] = field(default_factory=list)       # resolved gridRefs
    triggers: list[str] = field(default_factory=list)     # subset of {"tasking","grouping","prelim_ops"} found in text


@dataclass
class AnnotatedNode:
    node: Node
    entities: Entities
    path: str  # "trigger" or "section"


class EntityRegistry:
    def __init__(self) -> None:
        self.orbat = _load_json(ORBAT_PATH)
        self.gazetteer = _load_json(GAZETTEER_PATH)
        self.unit_codes = _load_json(UNIT_CODES_PATH)
        self.task_codes = _load_json(TASK_CODES_PATH)

        self._alias_to_unit_ref: dict[str, str] = {}
        for u in self.orbat["units"]:
            self._alias_to_unit_ref[u["unitRef"].lower()] = u["unitRef"]
            for alias in u.get("aliases", []):
                self._alias_to_unit_ref[alias.lower()] = u["unitRef"]

        self._place_to_grid: dict[str, str] = {
            p["name"].lower(): p["gridRef"] for p in self.gazetteer["places"]
        }

        # Longest-alias-first so "22 Bde (OPFOR)" matches before "22 Bde".
        self._alias_patterns = sorted(self._alias_to_unit_ref.keys(), key=len, reverse=True)
        self._place_patterns = sorted(self._place_to_grid.keys(), key=len, reverse=True)

    def resolve_units(self, text: str) -> list[str]:
        found: list[str] = []
        lower = text.lower()
        consumed = [False] * len(text)
        for alias in self._alias_patterns:
            start = 0
            while True:
                idx = lower.find(alias, start)
                if idx == -1:
                    break
                if not any(consumed[idx : idx + len(alias)]):
                    found.append(self._alias_to_unit_ref[alias])
                    for i in range(idx, idx + len(alias)):
                        consumed[i] = True
                start = idx + len(alias)
        return sorted(set(found))

    def resolve_places(self, text: str) -> list[str]:
        found = []
        lower = text.lower()
        for name in self._place_patterns:
            if name in lower:
                found.append(self._place_to_grid[name])
        return sorted(set(found))

    def detect_triggers(self, text: str) -> list[str]:
        lower = text.lower()
        found = []
        for trigger_type, keywords in self.task_codes["trigger_keywords"].items():
            if not isinstance(keywords, list):
                continue  # skips the "description" metadata key alongside the trigger-type lists
            if any(re.search(rf"\b{re.escape(kw.lower())}\b", lower) for kw in keywords):
                found.append(trigger_type)
        return found


def annotate(nodes: list[Node], registry: EntityRegistry | None = None) -> list[AnnotatedNode]:
    registry = registry or EntityRegistry()
    out: list[AnnotatedNode] = []
    for n in nodes:
        entities = Entities(
            units=registry.resolve_units(n.text),
            places=registry.resolve_places(n.text),
            triggers=registry.detect_triggers(n.text),
        )
        tables = set(n.tables)
        path = "trigger" if tables & TRIGGER_TABLES else "section"
        out.append(AnnotatedNode(node=n, entities=entities, path=path))
    return out


if __name__ == "__main__":
    import argparse

    # Run this as a module, not a script:
    #     python -m LLM_Parsing.oodb_pipeline.entity_pass --help
    # The package's imports are relative, so executing the file directly
    # has no parent package and cannot resolve them.
    from .ingest import ingest
    from .segment import segment

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path")
    args = ap.parse_args()
    result = ingest(args.path)
    nodes = segment(result.raw_text)
    for a in annotate(nodes):
        print(f"[{a.node.node_id}] path={a.path} units={a.entities.units} places={a.entities.places} triggers={a.entities.triggers}")
