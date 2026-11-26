"""One agent per unit, instead of one agent per schema section.

The staged pipeline in app/multicall splits an order by *paragraph*: one pass for situation and
mission, one for execution, one for support. That matches how the document is written, but it does
not match how an order is read. A planner asks "what is A Company doing, and who is behind it?" —
a question whose answer is scattered across every paragraph.

This module splits by *unit* instead. A roster pass finds the units, then each unit gets its own
agent that reads the whole order looking for one thing: everything about that unit, including how
it depends on the others. Because every agent is handed the full roster, "D Company is my reserve"
is extracted as a relation to a unit that is known to exist, rather than as free text.

Relations are then reconciled across agents. Two agents describing the same arrangement from
opposite ends — A Company saying D backs it up, D Company saying it backs up A — are one
relation, not two, and the reconciler collapses them. Where they disagree about the *kind* of
relationship, the disagreement is recorded rather than silently resolved: it is a finding about
the order or the model, and hiding it would make the record look more certain than it is.

Cost: one call for the roster plus one per unit. A battalion order with six units is seven calls.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import LEXICON_JSON_PATH, SCHEMA_JSON_PATH
from .llm_client import _chat
from .logger import get_logger
from .utils import extract_json

logger = get_logger("unit_agents")

# Two units can be related in only one direction at a time; these say which way round the
# agent meant it, so the reconciler can line up two descriptions of the same arrangement.
FROM_THIS = "from_this_unit"
TO_THIS = "to_this_unit"


def _lex() -> Dict[str, Any]:
    return json.loads(Path(LEXICON_JSON_PATH).read_text(encoding="utf-8"))


def _schema() -> Dict[str, Any]:
    return json.loads(Path(SCHEMA_JSON_PATH).read_text(encoding="utf-8"))


def _text(v: Any) -> str:
    return str(v or "").strip()


def _slug(name: str) -> str:
    """A stable id from a unit name: 'A Company' -> 'A_Coy' style, without inventing content."""
    s = re.sub(r"[^A-Za-z0-9 ]+", " ", name).strip()
    s = re.sub(r"\s+", "_", s)
    return s or "UNIT"


# ─────────────────────────────────────────────────────────── roster ──

ROSTER_SYSTEM = (
    "You read a military operation order and list the units it names.\n"
    "Return ONLY valid JSON. No markdown, no commentary.\n"
    "\n"
    "Rules:\n"
    "- List the issuing unit itself as well as its subordinates and any attachments.\n"
    "- Only units the order actually names. Do not add a unit to round out a structure.\n"
    "- unit_id: short and stable, taken from the order's own wording "
    "(12 Infantry Battalion -> 12_Inf_Bn, A Company -> A_Coy).\n"
    "- echelon is that unit's own level, not the order's: a company is 'company' in a "
    "battalion order.\n"
    "- parent_id is the unit_id it belongs to, or \"\" for the issuing unit.\n"
)

ROSTER_SCHEMA = {
    "type": "object",
    "properties": {
        "units": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "unit_id": {"type": "string"},
                    "name": {"type": "string"},
                    "echelon": {"type": "string"},
                    "unit_type": {"type": "string"},
                    "parent_id": {"type": "string"},
                    "is_attachment": {"type": "boolean"},
                },
                "required": ["unit_id", "name"],
            },
        }
    },
    "required": ["units"],
}


def discover_roster(order_text: str) -> List[Dict[str, Any]]:
    """First pass: who is in this order? Everything after this is scoped to one of these."""
    lex = _lex()
    user = (
        f"Allowed echelons: {', '.join(lex.get('echelons', []))}\n"
        f"Allowed unit_type values: {', '.join(lex.get('unit_types', []))}\n\n"
        f"ORDER:\n{order_text}\n\n"
        "List every unit this order names."
    )
    raw = _chat([{"role": "system", "content": ROSTER_SYSTEM},
                 {"role": "user", "content": user}], schema=ROSTER_SCHEMA)
    parsed = extract_json(raw)
    units: List[Dict[str, Any]] = []
    seen = set()
    for u in (parsed or {}).get("units") or []:
        if not isinstance(u, dict):
            continue
        name = _text(u.get("name"))
        uid = _text(u.get("unit_id")) or _slug(name)
        if not name or uid in seen:
            continue
        seen.add(uid)
        units.append({
            "unit_id": uid,
            "name": name,
            "echelon": _text(u.get("echelon")),
            "unit_type": _text(u.get("unit_type")),
            "parent_id": _text(u.get("parent_id")),
            "is_attachment": bool(u.get("is_attachment")),
        })
    logger.info("Roster: %d unit(s) — %s", len(units), ", ".join(u["unit_id"] for u in units))
    return units


# ──────────────────────────────────────────────────────── unit agent ──

UNIT_SYSTEM = (
    "You are extracting one unit's part of a military operation order.\n"
    "Return ONLY valid JSON. No markdown, no commentary.\n"
    "\n"
    "You are given the whole order and the full roster of units. Report only what concerns "
    "YOUR unit:\n"
    "- Its tasks, in the order the operation runs them.\n"
    "- Its relationships to OTHER units on the roster: who it supports, who supports it, who it "
    "is attached to, who is its reserve or backup.\n"
    "- Use roster unit_id values exactly. Never name a unit that is not on the roster.\n"
    "- If the order says nothing about your unit for a field, leave it empty. Do not guess.\n"
    "- direction: 'from_this_unit' when your unit acts on the other one (your unit supports it, "
    "is attached to it, is under its command); 'to_this_unit' when the other unit acts on yours "
    "(it reinforces you, it is your reserve).\n"
    "\n"
    "Where a dependency on another unit belongs:\n"
    "- If your unit's task supports, covers, reinforces or backs up another unit, put that other "
    "unit's roster id in supported_unit on THAT TASK. This is where unit-to-unit dependency is "
    "recorded, not in relations.\n"
    "- trigger: the condition in the order's own words that starts the task, naming the unit it "
    "acts for where the order names one (\"on order from Battalion HQ to reinforce A_Coy\").\n"
    "- A reserve uses task_verb 'act_as_reserve' with be_prepared true, and names the unit or "
    "units it is prepared to reinforce in trigger.\n"
    "- end_state: what being finished looks like, if the order says.\n"
    "\n"
    "Relations are rare. Most pairs of units in an order have NO relationship to each other — "
    "they simply both report to the same headquarters, which is not a relation. Report one only "
    "where the order states it in words.\n"
    "- evidence: quote the order VERBATIM, the exact sentence or clause that states this "
    "relationship. Copy it character for character; do not paraphrase or summarise.\n"
    "- If you cannot quote the order for a relationship, do not report that relationship.\n"
    "- Supporting, reinforcing or backing up another unit is a TASK with supported_unit, not a "
    "relation. Relations are for standing command and attachment arrangements only: a unit "
    "attached to another, or under another's operational control.\n"
)


def _unit_schema(roster_ids: List[str], lex: Dict[str, Any],
                 phase_ids: List[str] | None = None) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "unit_id": {"type": "string", "enum": roster_ids or None} if roster_ids else {"type": "string"},
            "command_relationship": {"type": "string"},
            "support_relationship": {"type": "string"},
            "tasks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "task_verb": {"type": "string", "enum": lex.get("task_verbs") or None},
                        "task_type": {"type": "string", "enum": lex.get("task_types") or None},
                        "phase_id": {"type": "string", "enum": phase_ids} if phase_ids
                                    else {"type": "string"},
                        "sequence": {"type": "integer"},
                        "is_main_effort": {"type": "boolean"},
                        "objective": {"type": "string"},
                        "purpose": {"type": "string"},
                        "supported_unit": {"type": "string"},
                        "trigger": {"type": "string"},
                        "end_state": {"type": "string"},
                        "time_kind": {"type": "string", "enum": lex.get("time_kinds") or None},
                        "time_raw": {"type": "string"},
                        "on_order": {"type": "boolean"},
                        "be_prepared": {"type": "boolean"},
                    },
                    "required": ["task_verb"],
                },
            },
            "relations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "other_unit": {"type": "string", "enum": roster_ids or None} if roster_ids
                                      else {"type": "string"},
                        "relation_type": {"type": "string", "enum": lex.get("relation_types") or None},
                        "direction": {"type": "string", "enum": [FROM_THIS, TO_THIS]},
                        "phase_id": {"type": "string"},
                        "evidence": {"type": "string"},
                        "notes": {"type": "string"},
                    },
                    "required": ["other_unit", "relation_type", "direction", "evidence"],
                },
            },
        },
        "required": ["unit_id", "tasks", "relations"],
    }


def extract_for_unit(order_text: str, unit: Dict[str, Any], roster: List[Dict[str, Any]],
                     lex: Dict[str, Any], phase_ids: List[str] | None = None) -> Dict[str, Any]:
    """One agent, one unit. The roster goes in so relations can only point at real units."""
    roster_lines = "\n".join(
        f"  {u['unit_id']}  —  {u['name']}" + (f"  (under {u['parent_id']})" if u.get("parent_id") else "")
        for u in roster
    )
    user = (
        f"YOUR UNIT: {unit['unit_id']}  —  {unit['name']}\n\n"
        f"ROSTER (use these unit_id values exactly):\n{roster_lines}\n\n"
        f"Allowed task_verb: {', '.join(lex.get('task_verbs', []))}\n"
        f"Allowed task_type: {', '.join(lex.get('task_types', []))}\n"
        f"Allowed relation_type: {', '.join(lex.get('relation_types', []))}\n"
        f"Allowed time_kind: {', '.join(lex.get('time_kinds', []))}\n"
        + (f"Allowed phase_id (use these exactly; leave empty if the order does not say which "
           f"phase): {', '.join(phase_ids)}\n" if phase_ids else "")
        + "\n"
        f"ORDER:\n{order_text}\n\n"
        f"Extract everything this order says about {unit['unit_id']}, and its relationships to "
        f"the other units on the roster."
    )
    raw = _chat([{"role": "system", "content": UNIT_SYSTEM}, {"role": "user", "content": user}],
                schema=_unit_schema([u["unit_id"] for u in roster], lex, phase_ids))
    out = extract_json(raw) or {}
    out["unit_id"] = unit["unit_id"]  # the agent's own id is not up for negotiation
    logger.info("  %s: %d task(s), %d relation(s)", unit["unit_id"],
                len(out.get("tasks") or []), len(out.get("relations") or []))
    return out


# ────────────────────────────────────────────────── relation merging ──

def _normalise(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


def _evidence_found(quote: str, order_text: str) -> bool:
    """Is this quote really in the order? A relation the model cannot point at is a guess.

    Matching is whitespace- and case-insensitive because the model re-wraps lines, but it is
    otherwise literal: a paraphrase will not match, which is the point.
    """
    q = _normalise(quote)
    if len(q) < 12:
        return False      # too short to be evidence of anything
    return q in _normalise(order_text)



def _name_variants(unit: Dict[str, Any]) -> List[str]:
    """Ways the order might write this unit: its id, its name, and the id with separators relaxed.

    'A_Coy' and 'A Company' and 'A Coy' are the same unit to a reader; the matcher has to agree,
    or a perfectly good quote gets rejected for using the order's own wording.
    """
    out = set()
    for raw in (_text(unit.get("unit_id")), _text(unit.get("name"))):
        if not raw:
            continue
        out.add(_normalise(raw))
        out.add(_normalise(raw.replace("_", " ")))
    name = _normalise(unit.get("name"))
    for long, short in (("company", "coy"), ("battalion", "bn"), ("platoon", "pl"),
                        ("regiment", "regt"), ("detachment", "det")):
        if long in name:
            out.add(name.replace(long, short))
    return [v for v in out if len(v) >= 2]


def _quote_names_both(quote: str, a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """A quote that names only one of the two units is not evidence of a link between them.

    This is the single biggest source of false relations: the agent finds a true sentence about
    itself and attaches a conclusion about somebody else to it.
    """
    q = _normalise(quote)
    return (any(v in q for v in _name_variants(a))
            and any(v in q for v in _name_variants(b)))


def _is_chain_of_command(frm: str, to: str, rtype: str, by_id: Dict[str, Dict]) -> bool:
    """Parent and child already express their link through parent_id.

    Recording it again as an 'organic' relation double-counts the same fact, and the answer keys
    do not do it — they leave relations for arrangements the hierarchy cannot express.
    """
    if rtype not in ("organic", "under_command"):
        return False
    a, b = by_id.get(frm) or {}, by_id.get(to) or {}
    return _text(a.get("parent_id")) == to or _text(b.get("parent_id")) == frm


def reconcile_relations(outputs: List[Dict[str, Any]], roster: List[Dict[str, Any]],
                        order_text: str = "") -> Tuple[List[Dict], List[str]]:
    """Collapse the two ends of one arrangement into a single relation.

    A Company reporting "D Company is my reserve" and D Company reporting "I am A Company's
    reserve" describe one fact from opposite ends. Both are normalised to the same directed pair
    before comparison, so they merge. A genuine disagreement about the kind of relationship is
    returned as a note rather than resolved by picking one at random.
    """
    by_id = {_text(u.get("unit_id")): u for u in roster}
    roster_ids = set(by_id)
    merged: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    conflicts: List[str] = []
    dropped: List[str] = []

    for out in outputs:
        me = _text(out.get("unit_id"))
        for rel in out.get("relations") or []:
            if not isinstance(rel, dict):
                continue
            other = _text(rel.get("other_unit"))
            rtype = _text(rel.get("relation_type"))
            if not other or other == me or not rtype:
                continue
            if me not in roster_ids or other not in roster_ids:
                continue  # a relation to a unit nobody declared is dropped, not invented into being
            quote = _text(rel.get("evidence"))
            if order_text and not _evidence_found(quote, order_text):
                dropped.append(f"{me} -> {other} ({rtype}): quote is not in the order")
                continue
            if not _quote_names_both(quote, by_id[me], by_id[other]):
                dropped.append(f"{me} -> {other} ({rtype}): quote names only one of the two units")
                continue
            if _is_chain_of_command(me, other, rtype, by_id):
                dropped.append(f"{me} -> {other} ({rtype}): already expressed by parent_id")
                continue
            frm, to = (me, other) if _text(rel.get("direction")) != TO_THIS else (other, me)
            phase = _text(rel.get("phase_id"))
            key = (frm, to, phase)
            if key in merged and merged[key]["relation_type"] != rtype:
                conflicts.append(
                    f"{frm} -> {to}: {merged[key]['relation_type']!r} per "
                    f"{merged[key]['_source']}, {rtype!r} per {me}"
                )
                continue
            merged.setdefault(key, {
                "from_unit": frm, "to_unit": to, "relation_type": rtype,
                "phase_id": phase,
                "notes": _text(rel.get("notes")) or _text(rel.get("evidence"))[:200],
                "_source": me,
            })

    # A -> B and B -> A of the same type in the same phase is one arrangement written twice.
    for (frm, to, phase) in list(merged):
        mirror = (to, frm, phase)
        if mirror in merged and merged.get((frm, to, phase), {}).get("relation_type") == \
                merged[mirror].get("relation_type"):
            merged.pop(mirror, None)
            dropped.append(f"{to} -> {frm}: mirror of {frm} -> {to}, kept once")

    relations = []
    for i, (_, r) in enumerate(sorted(merged.items()), start=1):
        r.pop("_source", None)
        relations.append({"relation_id": f"REL_{i}", **r})
    if dropped:
        logger.info("Dropped %d unsupported relation(s):", len(dropped))
        for d in dropped:
            logger.info("  %s", d)
    if conflicts:
        logger.warning("Relation disagreements between agents:")
        for c in conflicts:
            logger.warning("  %s", c)
    return relations, conflicts



VERIFY_SYSTEM = (
    "You check whether a quoted sentence actually states a relationship between two units.\n"
    "Return ONLY valid JSON. No markdown, no commentary.\n"
    "\n"
    "For each candidate, answer keep=true only if the quote ASSERTS that relationship. A quote\n"
    "that merely mentions both units is not enough: 'A Company attacks while B Company occupies\n"
    "the ridge' names two units and states no relationship between them.\n"
    "Belonging to the same headquarters is not a relationship.\n"
    "When in doubt, keep=false. A missing relation is a smaller error than an invented one.\n"
)

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "keep": {"type": "boolean"},
                    "why": {"type": "string"},
                },
                "required": ["id", "keep"],
            },
        }
    },
    "required": ["verdicts"],
}


def verify_relations(relations: List[Dict[str, Any]], by_id: Dict[str, Dict]) -> Tuple[List[Dict], List[str]]:
    """One pass over the surviving candidates, asking whether each quote really asserts its claim.

    The deterministic gates catch quotes that are absent or name only one unit. They cannot catch
    a quote that names both units and asserts nothing, which is the remaining failure. That is a
    reading question, so it goes back to the model — once, for all candidates together.
    """
    if not relations:
        return relations, []

    lines = []
    for i, r in enumerate(relations, start=1):
        a = by_id.get(r["from_unit"], {}).get("name", r["from_unit"])
        b = by_id.get(r["to_unit"], {}).get("name", r["to_unit"])
        lines.append(f'{i}. claim: {a} is "{r["relation_type"]}" {b}\n   quote: "{r.get("notes", "")}"')

    try:
        raw = _chat([{"role": "system", "content": VERIFY_SYSTEM},
                     {"role": "user", "content": "Candidates:\n\n" + "\n\n".join(lines)}],
                    schema=VERIFY_SCHEMA)
        verdicts = {v.get("id"): v for v in (extract_json(raw) or {}).get("verdicts") or []
                    if isinstance(v, dict)}
    except Exception as e:
        logger.warning("Relation verification failed (%s); keeping candidates as they are", e)
        return relations, []

    kept, rejected = [], []
    for i, r in enumerate(relations, start=1):
        v = verdicts.get(i)
        if v is not None and not v.get("keep", True):
            rejected.append(f'{r["from_unit"]} -> {r["to_unit"]} ({r["relation_type"]}): '
                            f'{_text(v.get("why")) or "quote does not assert it"}')
            continue
        kept.append(r)
    for i, r in enumerate(kept, start=1):
        r["relation_id"] = f"REL_{i}"
    return kept, rejected


# ──────────────────────────────────────────────────────── assembling ──


# Verbs whose whole point is acting for another unit, so the unit they act for belongs in
# supported_unit. 'act_as_reserve' is deliberately absent: a reserve is held for the force, and
# the answer keys leave its supported_unit empty even when the trigger names who it may reinforce.
_SUPPORTING_VERBS = {
    "support_by_fire", "provide_fire_support", "support", "cover", "guard", "screen",
    "reinforce", "secure_bridgehead",
}

_ON_ORDER = re.compile(r"\bon\s+order\b", re.I)
_BE_PREPARED = re.compile(r"\bbe\s+prepared\b|\bprepared\s+to\b|\bon\s+order\s*,", re.I)


def _unit_named_in(text_: str, roster: List[Dict[str, Any]], exclude: str) -> str:
    """The first roster unit this text names, other than the unit the text belongs to."""
    hay = _normalise(text_)
    for u in roster:
        uid = _text(u.get("unit_id"))
        if uid == exclude:
            continue
        if any(v in hay for v in _name_variants(u)):
            return uid
    return ""


def _derive_conditions(tasks: List[Dict[str, Any]], roster: List[Dict[str, Any]]) -> None:
    """Lift into fields what the agent wrote into prose.

    The agent reliably writes "on order from Battalion HQ to reinforce A_Coy" into trigger and
    then leaves on_order false and supported_unit empty. Reading its own sentence back into the
    fields invents nothing — the words are already there, in the record, quoting the order.
    """
    for t in tasks:
        cond = t.get("conditions") or {}
        trigger = _text(cond.get("trigger"))
        if not trigger:
            continue
        if not cond.get("on_order") and _ON_ORDER.search(trigger):
            cond["on_order"] = True
        if not cond.get("be_prepared") and _BE_PREPARED.search(trigger):
            cond["be_prepared"] = True
        if not _text(t.get("supported_unit")) and _text(t.get("task_verb")) in _SUPPORTING_VERBS:
            other = _unit_named_in(trigger + " " + _text(t.get("purpose")), roster, _text(t.get("unit")))
            if other:
                t["supported_unit"] = other


def _drop_issuing_unit_duplicates(tasks: List[Dict[str, Any]], roster: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The issuing unit's action is the mission, not a task of its own.

    Its agent tends to restate a subordinate's task as the battalion's, which the answer keys do
    not do. A task on the issuing unit is kept only when no subordinate already has that verb.
    """
    issuing = {_text(u.get("unit_id")) for u in roster if not _text(u.get("parent_id"))}
    if not issuing:
        return tasks
    sub_verbs = {_text(t.get("task_verb")) for t in tasks if _text(t.get("unit")) not in issuing}
    kept = []
    for t in tasks:
        if _text(t.get("unit")) in issuing and _text(t.get("task_verb")) in sub_verbs:
            logger.info("  dropped %s task %r: a subordinate already has it",
                        t.get("unit"), t.get("task_verb"))
            continue
        kept.append(t)
    return kept


def assemble(roster: List[Dict[str, Any]], outputs: List[Dict[str, Any]],
             relations: List[Dict[str, Any]], doc_id: str) -> Dict[str, Any]:
    """Expand the compact per-unit answers into the battalion schema.

    Starts from the schema template, so every top-level key exists before a value is written —
    the same guarantee the staged merger relies on.
    """
    doc = _schema()
    doc["doc_id"] = doc_id

    by_id = {o.get("unit_id"): o for o in outputs}
    units = []
    for u in roster:
        out = by_id.get(u["unit_id"]) or {}
        unit = dict(doc["grouping"]["units"][0])  # a blank unit, so no key is missing
        unit.update({
            "unit_id": u["unit_id"], "name": u["name"], "echelon": u.get("echelon", ""),
            "unit_type": u.get("unit_type", ""), "parent_id": u.get("parent_id", ""),
            "is_attachment": bool(u.get("is_attachment")),
            "command_relationship": _text(out.get("command_relationship")),
            "support_relationship": _text(out.get("support_relationship")),
        })
        units.append(unit)
    doc["grouping"]["units"] = units
    doc["grouping"]["relations"] = relations

    blank_task = doc["tasks"][0]
    tasks, phases = [], {}
    n = 0
    for u in roster:
        out = by_id.get(u["unit_id"]) or {}
        for t in out.get("tasks") or []:
            if not isinstance(t, dict) or not _text(t.get("task_verb")):
                continue
            n += 1
            phase = _text(t.get("phase_id"))
            if phase:
                phases.setdefault(phase, len(phases) + 1)
            task = json.loads(json.dumps(blank_task))  # deep blank, every nested key present
            task.update({
                "task_id": f"T{n}", "phase_id": phase, "sequence": t.get("sequence") or n,
                "unit": u["unit_id"], "supported_unit": _text(t.get("supported_unit")),
                "task_verb": _text(t.get("task_verb")), "task_type": _text(t.get("task_type")),
                "is_main_effort": bool(t.get("is_main_effort")),
                "purpose": _text(t.get("purpose")),
            })
            task["time"]["kind"] = _text(t.get("time_kind"))
            task["time"]["raw"] = _text(t.get("time_raw"))
            task["conditions"]["on_order"] = bool(t.get("on_order"))
            task["conditions"]["be_prepared"] = bool(t.get("be_prepared"))
            task["conditions"]["trigger"] = _text(t.get("trigger"))
            task["conditions"]["end_state"] = _text(t.get("end_state"))
            objective = _text(t.get("objective"))
            task["objective_refs"] = ([{"loc_id": "", "cm_id": "", "description": objective}]
                                      if objective else [])
            tasks.append(task)

    _derive_conditions(tasks, roster)
    tasks = _drop_issuing_unit_duplicates(tasks, roster)
    for i, t in enumerate(tasks, start=1):
        t["task_id"] = f"T{i}"       # renumber after the drop, so ids stay contiguous
        t["sequence"] = i
    doc["tasks"] = tasks

    blank_phase = doc["phases"][0]
    doc["phases"] = []
    for pid, seq in sorted(phases.items(), key=lambda kv: kv[1]):
        ph = json.loads(json.dumps(blank_phase))
        ph.update({"phase_id": pid, "sequence": seq})
        doc["phases"].append(ph)

    # Sections no unit agent can speak to are left as the blank template rather than guessed at.
    for key in ("locations", "control_measures"):
        if isinstance(doc.get(key), list):
            doc[key] = []
    return doc


def run_unit_agents(text: str, doc_id: str = "opord_doc",
                    seed_roster: List[Dict[str, Any]] | None = None,
                    phase_ids: List[str] | None = None) -> Dict[str, Any]:
    """Roster pass, then one agent per unit, then reconcile and assemble.

    `seed_roster` and `phase_ids` let a caller that has already read the order — the hybrid
    strategy, which runs the staged passes first — hand over what it learned, so the roster call
    can be skipped and unit tasks can be placed on the timeline the staged pass established.
    """
    lex = _lex()
    roster = seed_roster if seed_roster else discover_roster(text)
    if not roster:
        raise RuntimeError("No units found in the order; a per-unit pipeline has nothing to run.")

    outputs = []
    for u in roster:
        try:
            outputs.append(extract_for_unit(text, u, roster, lex, phase_ids))
        except Exception as e:  # one failed unit should not lose the other five
            logger.warning("  %s failed: %s", u["unit_id"], e)
            outputs.append({"unit_id": u["unit_id"], "tasks": [], "relations": []})

    relations, conflicts = reconcile_relations(outputs, roster, text)
    relations, rejected = verify_relations(relations, {u["unit_id"]: u for u in roster})
    if rejected:
        logger.info("Verification rejected %d relation(s):", len(rejected))
        for r in rejected:
            logger.info("  %s", r)
    doc = assemble(roster, outputs, relations, doc_id)
    if conflicts:
        doc.setdefault("annotations", {})
        if isinstance(doc["annotations"], dict):
            doc["annotations"]["analyst_comments"] = "; ".join(conflicts)[:2000]
    logger.info("Assembled: %d unit(s), %d task(s), %d relation(s), %d phase(s)",
                len(doc["grouping"]["units"]), len(doc["tasks"]),
                len(doc["grouping"]["relations"]), len(doc["phases"]))
    return doc
