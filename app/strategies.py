"""The four extraction strategies, over the ten DB-from-Op-Order tables.

`app/pipeline_spec.py` declares what each one does; this runs it. The v1 comparison measured
single call, staged, per-unit and hybrid against the nested battalion record; these are the same
four bets against the flat ten-table schema:

    whole      ten passes, each given the entire order          (v1: single call)
    grounded   paragraph split, narrow calls, span-verified     (v1: staged four-pass)
    per_unit   a roster pass, then one agent per unit           (v1: per-unit agents)
    hybrid     grounded, then agents only for units it missed   (v1: hybrid)

The per-unit and hybrid strategies exist for the one finding the deck could not score: on a large
order the staged strategy stopped finding units — 4 of 10 on OO33 — while the per-unit strategy
found all ten and lost the phase timeline instead. The hybrid's gate is the cost control: it
counts what the primary strategy missed, and pays for agents only for those units.

Two of the deck's four evidence gates are structural here rather than enforced after the fact.
`RelatedTo` is set only from a unit the line itself names, so "the quote is in the order" and
"the quote names both units" cannot fail; what remains to check is that a claim is not about the
unit itself and not a duplicate of one already made.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable

from . import grounded as G
from .doc_blocks import groups as group_blocks, segment
from .logger import get_logger
from .pipeline_spec import STRATEGIES
from .schema_v2 import template, validate

logger = get_logger("strategies")

# How many units the primary strategy has to have missed before the supplement is worth running.
SUPPLEMENT_MIN_EXTRA_UNITS = int(os.getenv("SUPPLEMENT_MIN_EXTRA_UNITS", "1"))

# Tables the supplement may add rows to.
ROW_TABLES = ("Tasking", "Grouping")
# Tables that count as the record knowing about a unit. UnitData belongs here and not above: a
# unit can be named in the order's order of battle without being given a task or an attachment,
# and such a unit is covered, not missing. Leaving UnitData out made the hybrid fire on OO33 for
# Support Company, Antitank Platoon and Surveillance Platoon — all three already in the record.
COVERAGE_TABLES = ("Tasking", "Grouping", "UnitData")


# ── roster ────────────────────────────────────────────────────

def roster(blocks: list[dict]) -> list[tuple[str, str]]:
    """(unit, the block that names it) for every unit this order is built from.

    Deterministic: a unit is named by a heading under EXECUTION, or by a sub-unit label inside a
    grouping line ("Antitank Platoon. Detach two x ATGM detachments..."). The v1 roster was a
    model call; here the headings already carry it, and a pass that cannot be wrong is better
    than one that can.
    """
    import re

    out: list[tuple[str, str]] = []
    seen: list[str] = []
    for b in blocks:
        name = ""
        if (b["kind"] == "subsection" and G.norm(b["section"]).startswith("execution")
                and not G._STRUCTURAL.match(b["text"])):
            name = b["text"]
        elif b["kind"] == "body":
            m = re.match(r"^((?:[A-Z][A-Za-z]*\s+)*(?:Platoon|Pl|Troop|Section|Battery))\s*[.:]",
                         b["text"])
            if m:
                name = " ".join(m.group(1).split())
        if not name or not name.strip():
            continue
        if any(G.same_unit(name, x) for x in seen):
            continue
        seen.append(name)
        out.append((name, b["id"]))
    return out


def missing_units(rec: dict, names: list[str]) -> list[str]:
    """Units the roster names that the record has no row for, in any row table."""
    out = []
    for name in names:
        covered = any(G.same_unit(r.get("UnitName"), name) or G.same_unit(r.get("GroupedTo"), name)
                      for t in COVERAGE_TABLES for r in (rec.get(t) or []) if isinstance(r, dict))
        if not covered:
            out.append(name)
    return out


# ── per-unit ──────────────────────────────────────────────────

def _unit_groups(gs: list[dict], unit: str) -> list[dict]:
    return [g for g in gs if g.get("subsection") and G.same_unit(g["subsection"], unit)]


def _run_unit(B: G.Builder, groups_for_unit: list[dict], phases: list[int] | None = None) -> None:
    """One agent's worth of work: that unit's own paragraphs, and nothing else.

    `phases` is what a unit's paragraphs cannot reveal — the deck's finding that no single
    company's paragraph says what the phases are. The hybrid passes them in; the pure per-unit
    strategy does not have them, and that is the strategy's measured weakness, not a bug.
    """
    for g in groups_for_unit:
        want = G.route(g)
        if "Grouping" in want:
            G._grouping(B, g, G._ask(g, "Grouping") if "Grouping" in G.ASK else [])
        if "Tasking" in want:
            G._tasking(B, g, G._ask(g, "Tasking") if "Tasking" in G.ASK else [])
    if phases:
        # A task the order places in a phase the unit's own paragraph does not name keeps the
        # phase the primary strategy established, rather than being left unplaced.
        for row in B.rec["Tasking"]:
            if row.get("Phaseno") in (None, "") and len(phases) == 1:
                row["Phaseno"] = phases[0]


def _dedupe_rows(rec: dict) -> int:
    """Gate 4: a row that says what another row in the same table already says is dropped."""
    dropped = 0
    for table in ROW_TABLES:
        rows, keep, seen = rec.get(table) or [], [], set()
        for r in rows:
            if not isinstance(r, dict):
                continue
            key = tuple(G.norm(r.get(f)) for f in sorted(r))
            if key in seen:
                dropped += 1
                continue
            seen.add(key)
            keep.append(r)
        rec[table] = keep
    return dropped


def _gate_self_reference(rec: dict) -> int:
    """Gate 3: a row cannot be in relation to the unit it belongs to."""
    cleared = 0
    for row in rec.get("Tasking") or []:
        if not isinstance(row, dict):
            continue
        rel = row.get("RelatedTo")
        if rel and G.same_unit(rel, row.get("UnitName")):
            row["RelatedTo"], row["RelatedToPuropse"] = "", ""
            cleared += 1
    return cleared


# ── the strategies ────────────────────────────────────────────

def run_whole(source: str, doc_id: str) -> tuple[dict, dict]:
    from .pipeline import _resolve_opord_path
    from .table_agents import run_table_agents

    path = _resolve_opord_path(source) if not source.startswith("\n") else None
    text = ""
    if path is not None:
        if path.suffix.lower() == ".docx":
            text = "\n".join(b["text"] for b in segment(str(path)))
        else:
            text = path.read_text(encoding="utf-8", errors="ignore")
    rec = run_table_agents(text, doc_id=doc_id)
    return rec, {"blocks": [], "cells": [], "rejected": [],
                 "summary": {"note": "the whole-order strategy sees no paragraph boundaries, "
                                     "so no cell can be traced to one"}}


def run_grounded(source: str, doc_id: str) -> tuple[dict, dict]:
    return G.run(source, doc_id=doc_id)


def run_per_unit(source: str, doc_id: str) -> tuple[dict, dict]:
    t0 = time.time()
    blocks = segment(source)
    gs = group_blocks(blocks)
    B = G.Builder(blocks)
    G._front_matter(B, blocks)

    names = [n for n, _ in roster(blocks)]
    logger.info("PER-UNIT — roster: %s", ", ".join(names) or "(none)")
    if not names:
        return B.rec, G._mapping(B, blocks, [(g, []) for g in gs], time.time() - t0)

    for unit in names:
        _run_unit(B, _unit_groups(gs, unit))
    G._unit_data(B, blocks)

    _gate_self_reference(B.rec)
    _dedupe_rows(B.rec)
    plan = [(g, G.route(g)) for g in gs]
    ok, errors, warnings = validate(B.rec)
    logger.info("PER-UNIT COMPLETE — %d unit(s), valid=%s, %.1fs", len(names), ok, time.time() - t0)
    return B.rec, G._mapping(B, blocks, plan, time.time() - t0)


def run_hybrid(source: str, doc_id: str) -> tuple[dict, dict]:
    t0 = time.time()
    rec, mapping = G.run(source, doc_id=doc_id)

    blocks = segment(source)
    names = [n for n, _ in roster(blocks)]
    missing = missing_units(rec, names)
    mapping.setdefault("summary", {})["hybrid"] = {
        "roster": names, "missing": missing,
        "threshold": SUPPLEMENT_MIN_EXTRA_UNITS,
        "supplement_ran": len(missing) >= SUPPLEMENT_MIN_EXTRA_UNITS and bool(missing),
    }
    if not missing or len(missing) < SUPPLEMENT_MIN_EXTRA_UNITS:
        logger.info("HYBRID — roster %d unit(s), none missing; returning grounded untouched",
                    len(names))
        return rec, mapping

    logger.info("HYBRID — grounded missed %s; supplementing", ", ".join(missing))
    gs = group_blocks(blocks)
    phases = sorted({r["PhNumer"] for r in rec.get("PhaseInfo") or []
                     if isinstance(r, dict) and isinstance(r.get("PhNumer"), int)})
    sup = G.Builder(blocks)
    sup.rec["MetaData"] = dict(rec["MetaData"])
    for unit in missing:
        _run_unit(sup, _unit_groups(gs, unit), phases=phases)

    added = _merge_supplement(rec, sup.rec, missing)
    _gate_self_reference(rec)
    _dedupe_rows(rec)
    mapping["summary"]["hybrid"]["rows_added"] = added
    mapping["cells"].extend(c.as_dict() for c in sup.cells)
    logger.info("HYBRID COMPLETE — %d row(s) added, %.1fs", added, time.time() - t0)
    return rec, mapping


def _merge_supplement(rec: dict, sup: dict, missing: list[str]) -> int:
    """Add the supplement's rows for the missing units only, never overwriting.

    The primary record is authoritative, as in v1: a unit it already covers is left exactly as it
    was, and a row is added only where the record has none for that unit and phase.
    """
    added = 0
    for table in ROW_TABLES:
        have = rec.setdefault(table, [])
        for row in sup.get(table) or []:
            if not isinstance(row, dict):
                continue
            who = row.get("UnitName") or row.get("GroupedTo")
            if not any(G.same_unit(who, m) for m in missing):
                continue
            clash = any(G.same_unit(r.get("UnitName"), row.get("UnitName"))
                        and r.get("Phaseno") == row.get("Phaseno")
                        for r in have if isinstance(r, dict))
            if clash:
                continue
            have.append(row)
            added += 1
    return added


RUNNERS: dict[str, Callable[[str, str], tuple[dict, dict]]] = {
    "whole": run_whole,
    "grounded": run_grounded,
    "per_unit": run_per_unit,
    "hybrid": run_hybrid,
}


def run(strategy: str, source: str, doc_id: str = "opord_doc") -> tuple[dict, dict]:
    if strategy not in RUNNERS:
        raise ValueError(f"unknown strategy {strategy!r}; one of {', '.join(RUNNERS)}")
    t0 = time.time()
    rec, mapping = RUNNERS[strategy](source, doc_id)
    if not isinstance(rec, dict):
        rec = template()
    mapping.setdefault("summary", {})["strategy"] = strategy
    mapping["summary"]["elapsed_s"] = round(time.time() - t0, 1)
    mapping["summary"]["declared"] = {
        k: v for k, v in STRATEGIES[strategy].items() if k != "stages"}
    return rec, mapping


def describe(strategy: str) -> dict[str, Any]:
    return STRATEGIES[strategy]
