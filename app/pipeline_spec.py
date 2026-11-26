"""The extraction pipelines, declared as data.

The strategy comparison deck draws four pipelines as diagrams: boxes for model calls,
deterministic code, gates and artifacts. Those diagrams were drawn by hand, which means they can
disagree with the code and nobody would notice. Here the diagram IS the program: `app/strategies.py`
executes the steps named below, `scripts/pipeline_json.py` serialises the same structure, so the
JSON hierarchy and the running pipeline cannot drift apart.

Four kinds of step, exactly as the deck colours them:

    model          a request to the language model
    deterministic  ordinary code — parsing, merging, deriving, normalising
    gate           a decision that can stop work or reject a value
    artifact       something produced and kept

The v1 strategies (single / staged / per-unit / hybrid) targeted the nested battalion record.
These target the ten DB-from-Op-Order tables, and the mapping of one onto the other is:

    v1 single call        -> whole      ten passes, each given the entire order
    v1 staged four-pass   -> grounded   deterministic paragraph split, then narrow calls
    v1 per-unit agents    -> per_unit   a roster pass, then one call per unit
    v1 hybrid             -> hybrid     grounded, then per-unit only for units it missed

The one structural change is in `grounded`: v1 split the order into five doctrinal sections and
asked for a schema slice per section, while this splits it into paragraphs and asks per (group,
table). The reason is the ten tables are not sections — a single paragraph under a unit's
"Grouping" heading feeds `Grouping`, and the identical sentence under "Tasks" feeds `Tasking`,
so position, not section, decides the target.
"""
from __future__ import annotations

from typing import Any

MODEL, CODE, GATE, ARTIFACT = "model", "deterministic", "gate", "artifact"


def step(id: str, kind: str, title: str, fn: str = "", detail: str = "",
         tables: tuple[str, ...] = (), **extra: Any) -> dict:
    out = {"id": id, "kind": kind, "title": title}
    if fn:
        out["fn"] = fn
    if detail:
        out["detail"] = detail
    if tables:
        out["tables"] = list(tables)
    out.update(extra)
    return out


def stage(id: str, title: str, steps: list[dict], detail: str = "") -> dict:
    out = {"id": id, "title": title, "steps": steps}
    if detail:
        out["detail"] = detail
    return out


# ── shared head and tail ──────────────────────────────────────
# Every strategy loads the order the same way and ends the same way, which is what makes the
# comparison a comparison of strategies rather than of plumbing.

def _load(seg: bool) -> list[dict]:
    out = [step("load", CODE, "Load the order", "app.pipeline._resolve_opord_path",
                ".docx or .txt, resolved from an example id or a path")]
    if seg:
        out.append(step("segment", CODE, "Segment into paragraphs", "app.doc_blocks.segment",
                        "numbered paragraphs, each with its heading path; the outline is read "
                        "from Word styles or from the order's own numbering"))
    return out


def _tail(span_gate: bool = True) -> list[dict]:
    out = []
    if span_gate:
        out.append(step("span_gate", GATE, "Span check",
                        "app.grounded.Builder.verified",
                        "a model-proposed value is kept only if the paragraph it cites contains "
                        "it (verbatim) or supports it (as an ordered subsequence of its words); "
                        "otherwise the attribute is left empty"))
    out += [
        step("derive", CODE, "Derive the coded attributes", "app.grounded.task_code",
             "Task, TimingType, Duration, Phaseno and the date-time groups are computed from the "
             "paragraph rather than asked for — a 4B model does not classify a three-code field "
             "reliably", tables=("Tasking", "PhaseInfo", "Grouping", "PrelimOpsInfo")),
        step("validate", GATE, "Validate against the specification", "app.schema_v2.validate",
             "cardinality, then declared attribute types, then the closed code lists; a value "
             "outside an open list is a warning, outside a closed one an error"),
        step("record", ARTIFACT, "The ten-table record", detail="schema_v2 template, every table present"),
    ]
    return out


_TEMPLATE = step("template", CODE, "Print the form blank first", "app.schema_v2.template",
                 "the record starts as all ten tables, empty, so a pass that returns nothing "
                 "leaves an empty table rather than a missing one")

# ── the four strategies ───────────────────────────────────────

STRATEGIES: dict[str, dict] = {

    "whole": {
        "title": "Whole order, one pass per table",
        "v1_name": "single call",
        "model_calls": "10",
        "summary": "Each of the ten tables is asked for separately, and every pass is given the "
                   "entire order. No paragraph boundary survives into the answer, so nothing can "
                   "be traced back to where it was read.",
        "weakness": "invents rows nothing supports, and guesses coded attributes",
        "stages": [
            stage("read", "Read", _load(seg=False)),
            stage("extract", "Ten model calls", [
                _TEMPLATE,
                step("per_table", MODEL, "One request per table", "app.table_agents.extract_table",
                     "the whole order plus one table's attributes, types and codes", count=10),
                step("recode", CODE, "Recode Task from the row's own words",
                     "app.table_agents._recode_task",
                     "the model returned a near-constant Task code across runs, so the code is "
                     "derived from the row text instead"),
            ]),
            stage("finish", "Assemble", _tail(span_gate=False)),
        ],
    },

    "grounded": {
        "title": "Paragraph-anchored, span-verified",
        "v1_name": "staged four-pass",
        "model_calls": "one per (routed group, table) — 15 on OO33",
        "summary": "The order's outline is a grammar. Split it into paragraphs, send each group "
                   "to the tables its position can feed, ask the model only for the free text "
                   "over that group alone, and keep a value only if its paragraph supports it.",
        "weakness": "needs an outline it can parse; an order with neither Word headings nor "
                    "numbered sections extracts almost nothing",
        "stages": [
            stage("read", "Read and split", _load(seg=True)),
            stage("route", "Route by position", [
                step("route", CODE, "Decide which tables each group can feed",
                     "app.grounded.route",
                     "EXECUTION > A Company > Grouping feeds Grouping; the same sentence under "
                     "Tasks feeds Tasking; ADMINISTRATION feeds nothing"),
                step("unroutable", GATE, "A group routed nowhere produces nothing",
                     detail="recorded in the mapping with the reason, rather than guessed at"),
            ]),
            stage("propose", "Ask the model for the free text only", [
                _TEMPLATE,
                step("ask", MODEL, "One request per (group, table)", "app.grounded._ask",
                     "a few hundred characters instead of the whole order; the model is asked "
                     "only for the open-vocabulary attributes and must name the paragraph each "
                     "row came from",
                     tables=("Tasking", "Grouping", "PrelimOpsInfo", "OwnSitInfo", "ComdElectr")),
                step("rules", CODE, "Read the regular attributes from the line's grammar",
                     "app.grounded._tasking",
                     "unit from the heading, phase from the line's prefix, action from its verb, "
                     "objective from its noun phrase, time from app.dtg",
                     tables=("Tasking", "Grouping", "PhaseInfo", "MetaData", "SitInfo")),
                step("derive_tables", CODE, "Derive the tables that follow from the others",
                     "app.grounded._area_defining",
                     "an area exists because a task takes it; a unit exists because the order "
                     "gives it a heading or groups from it",
                     tables=("AreaDefining", "UnitData")),
            ]),
            stage("finish", "Verify and assemble", _tail() + [
                step("mapping", ARTIFACT, "Paragraph -> cell mapping", "app.grounded._mapping",
                     "every cell's source paragraph, every paragraph's cells, and the reason for "
                     "each paragraph that produced none"),
            ]),
        ],
    },

    "per_unit": {
        "title": "One agent per unit",
        "v1_name": "per-unit agents",
        "model_calls": "1 + N",
        "summary": "A roster pass lists the units, then one agent reads each unit's own "
                   "paragraphs and nothing else. It scales with the order of battle rather than "
                   "with the length of the order.",
        "weakness": "an agent reading one unit's paragraphs cannot see the phase timeline or the "
                    "document-level tables, so MetaData, SitInfo and PhaseInfo stay empty",
        "stages": [
            stage("read", "Read and split", _load(seg=True)),
            stage("roster", "Who is in this order?", [
                step("roster", CODE, "List the units", "app.strategies.roster",
                     "every heading under EXECUTION that names a unit, plus the sub-units named "
                     "inside a grouping line"),
                step("roster_empty", GATE, "No units found -> stop",
                     detail="returns the empty template rather than guessing a roster"),
            ]),
            stage("agents", "One agent per unit", [
                _TEMPLATE,
                step("unit_agent", MODEL, "Extract for one unit", "app.grounded._ask",
                     "that unit's paragraphs only", count="N",
                     tables=("Tasking", "Grouping")),
            ]),
            stage("gates", "Four gates on every cross-unit claim", [
                step("gate_quote", GATE, "The quote is in the order",
                     "app.grounded.Builder.verified"),
                step("gate_names", GATE, "The quote names the other unit",
                     "app.grounded.units_in",
                     "RelatedTo is set only from a unit the line itself names"),
                step("gate_self", GATE, "The other unit is not this unit",
                     "app.grounded.same_unit"),
                step("gate_dupe", GATE, "Not a duplicate of a claim already made",
                     "app.strategies._dedupe_rows"),
            ]),
            stage("finish", "Assemble", _tail()),
        ],
    },

    "hybrid": {
        "title": "Grounded, supplemented per unit only where it came up short",
        "v1_name": "hybrid",
        "model_calls": "grounded + 1 (+ N)",
        "summary": "Run grounded, take an independent roster, and compare. If grounded produced "
                   "no rows for a unit the roster names, send an agent for that unit alone. "
                   "Grounded's record is authoritative and is never overwritten.",
        "weakness": "on an order grounded already covers, the supplement never fires and the "
                    "hybrid is grounded plus the cost of the roster pass",
        "stages": [
            stage("primary", "Grounded, in full", [
                step("grounded", CODE, "Run the grounded pipeline", "app.grounded.run",
                     "its record is the record"),
            ]),
            stage("gate", "Did it miss anybody?", [
                step("roster", CODE, "Independent roster", "app.strategies.roster"),
                step("missing", CODE, "Units with no row in the record",
                     "app.strategies.missing_units"),
                step("supplement_gate", GATE,
                     "Fewer than SUPPLEMENT_MIN_EXTRA_UNITS missing -> return grounded untouched",
                     detail="the gate is the cost control: on an order grounded covers, the "
                            "agents are never paid for"),
            ]),
            stage("supplement", "Only for the units that are missing", [
                step("unit_agent", MODEL, "One agent per missing unit", "app.grounded._ask",
                     "seeded with the phases grounded already found — the one thing a unit's own "
                     "paragraphs cannot reveal", count="N missing",
                     tables=("Tasking", "Grouping")),
                step("merge", CODE, "Merge, grounded authoritative",
                     "app.strategies._merge_supplement",
                     "missing units added whole; a row is added only where the record has none "
                     "for that unit and phase; nothing existing is overwritten"),
            ]),
            stage("finish", "Assemble", _tail()),
        ],
    },
}


def as_tree(name: str) -> dict:
    """One strategy as a nested object: strategy -> stages -> steps."""
    spec = STRATEGIES[name]
    return {"strategy": name, **{k: v for k, v in spec.items() if k != "stages"},
            "stages": spec["stages"]}


def step_counts(name: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for st in STRATEGIES[name]["stages"]:
        for s in st["steps"]:
            out[s["kind"]] = out.get(s["kind"], 0) + 1
    return out
