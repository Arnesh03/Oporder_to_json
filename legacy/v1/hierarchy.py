"""A unit-centric view of an extracted OPORD.

The stored record is flat and normalised: units, relations and tasks are separate lists that
point at each other by id. That shape is right for validation and for comparing against gold —
every fact lives in exactly one place — but it is hard to read, because answering "what is
A Company doing?" means scanning three lists and joining them by hand.

This module performs that join once and returns the same facts arranged the way a planner reads
them: each unit, then its grouping and its tasks, each broken down by phase. Nothing is added or
dropped; a relation that names two units appears under both, which is duplication the flat form
deliberately avoids and a reading view deliberately wants.
"""
from __future__ import annotations

from typing import Any, Dict, List

# A relation or task with no phase named is not "missing a phase" — it applies throughout the
# operation, so it gets its own bucket rather than being silently filed under phase one.
ALL_PHASES = "all_phases"


def _text(value: Any) -> str:
    return str(value or "").strip()


# "in_support_of <- D Company" is the stored fact; "backed up by D Company" is what an order
# actually says. The phrasing differs by direction, because a relation read from the other end
# is a different sentence about the same arrangement.
_RELATION_PHRASING = {
    "in_support_of":   ("in support of {o}", "backed up by {o}"),
    "support":         ("supports {o}", "supported by {o}"),
    "direct_support":  ("in direct support of {o}", "receives direct support from {o}"),
    "ds":              ("in direct support of {o}", "receives direct support from {o}"),
    "general_support": ("in general support of {o}", "receives general support from {o}"),
    "attached":        ("attached to {o}", "has {o} attached"),
    "organic":         ("organic to {o}", "{o} is organic to it"),
    "opcon":           ("under operational control of {o}", "has operational control of {o}"),
    "tacon":           ("under tactical control of {o}", "has tactical control of {o}"),
    "under_command":   ("under command of {o}", "commands {o}"),
}


def phrase_relation(relation_type: str, role: str, other_name: str) -> str:
    """Plain-language rendering of one relation, from this unit's point of view."""
    other = other_name or "another unit"
    pair = _RELATION_PHRASING.get(_text(relation_type).lower())
    if not pair:
        arrow = "to" if role == "from" else "from"
        return f"{_text(relation_type) or 'related'} {arrow} {other}"
    return pair[0 if role == "from" else 1].format(o=other)


def _phase_order(doc: Dict[str, Any]) -> List[str]:
    """Phase ids in the order the operation runs them, not the order they were written."""
    phases = [p for p in (doc.get("phases") or []) if isinstance(p, dict)]

    def key(p: Dict[str, Any]) -> tuple:
        seq = p.get("sequence")
        return (0, seq) if isinstance(seq, int) else (1, 0)

    return [_text(p.get("phase_id")) for p in sorted(phases, key=key) if _text(p.get("phase_id"))]


def _phase_labels(doc: Dict[str, Any]) -> Dict[str, str]:
    """Readable name per phase id, falling back to the id when the order never named it."""
    out: Dict[str, str] = {}
    for p in doc.get("phases") or []:
        if not isinstance(p, dict):
            continue
        pid = _text(p.get("phase_id"))
        if pid:
            out[pid] = _text(p.get("name")) or pid
    out[ALL_PHASES] = "Throughout (no phase stated)"
    return out


def _empty_buckets(phase_ids: List[str]) -> Dict[str, list]:
    return {pid: [] for pid in [*phase_ids, ALL_PHASES]}


def _bucket_for(phase_id: Any, buckets: Dict[str, list]) -> list:
    """Route a record to its phase bucket; anything unrecognised goes to the throughout bucket."""
    pid = _text(phase_id)
    return buckets[pid] if pid in buckets else buckets[ALL_PHASES]


def to_unit_hierarchy(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Regroup a validated OPORD record as unit -> {grouping, tasks} -> phase -> records."""
    if not isinstance(doc, dict):
        return {"doc_id": "", "phases": [], "units": [], "unassigned": {}}

    grouping = doc.get("grouping") or {}
    units = [u for u in (grouping.get("units") or []) if isinstance(u, dict)]
    relations = [r for r in (grouping.get("relations") or []) if isinstance(r, dict)]
    tasks = [t for t in (doc.get("tasks") or []) if isinstance(t, dict)]

    phase_ids = _phase_order(doc)
    labels = _phase_labels(doc)

    # Locations are referenced by id from inside tasks; resolving them here means the reader
    # sees "OBJ OAKRIDGE" instead of chasing an identifier into another list.
    loc_names = {
        _text(l.get("loc_id")): _text(l.get("name"))
        for l in (doc.get("locations") or []) if isinstance(l, dict) and _text(l.get("loc_id"))
    }

    by_id: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for u in units:
        uid = _text(u.get("unit_id"))
        if not uid or uid in by_id:
            continue
        by_id[uid] = {
            "unit_id": uid,
            "name": _text(u.get("name")) or uid,
            "echelon": _text(u.get("echelon")),
            "unit_type": _text(u.get("unit_type")),
            "parent_id": _text(u.get("parent_id")),
            "is_attachment": bool(u.get("is_attachment")),
            "is_main_effort": False,
            "grouping": _empty_buckets(phase_ids),
            "tasks": _empty_buckets(phase_ids),
        }
        order.append(uid)

    # Records naming a unit that was never declared are kept rather than dropped: a dangling
    # reference is a real finding, and hiding it here would make the view disagree with the
    # validator that reports it.
    unassigned: Dict[str, list] = {"tasks": [], "relations": []}

    # A unit's own record carries grouping facts even when the order states no explicit relation:
    # who it belongs to, whether it is attached, and under what command or support relationship.
    # effective_from_phase / effective_to_phase scope those to part of the operation, so they are
    # filed per phase rather than stated once and left ambiguous.
    for u in units:
        uid = _text(u.get("unit_id"))
        if uid not in by_id:
            continue
        standing = {
            "kind": "standing",
            "parent_id": _text(u.get("parent_id")),
            "parent_name": by_id.get(_text(u.get("parent_id")), {}).get("name", ""),
            "command_relationship": _text(u.get("command_relationship")),
            "support_relationship": _text(u.get("support_relationship")),
            "is_attachment": bool(u.get("is_attachment")),
            "specialisations": [s for s in (u.get("specialisations") or []) if _text(s)],
        }
        if not any((standing["parent_id"], standing["command_relationship"],
                    standing["support_relationship"], standing["is_attachment"],
                    standing["specialisations"])):
            continue
        frm_phase, to_phase = _text(u.get("effective_from_phase")), _text(u.get("effective_to_phase"))
        if not frm_phase and not to_phase:
            spans = [ALL_PHASES]
        else:
            start = phase_ids.index(frm_phase) if frm_phase in phase_ids else 0
            end = phase_ids.index(to_phase) if to_phase in phase_ids else len(phase_ids) - 1
            spans = phase_ids[start:end + 1] or [ALL_PHASES]
        for pid in spans:
            _bucket_for(pid, by_id[uid]["grouping"]).append(dict(standing))

    for r in relations:
        frm, to = _text(r.get("from_unit")), _text(r.get("to_unit"))
        rel = {
            "relation_id": _text(r.get("relation_id")),
            "relation_type": _text(r.get("relation_type")),
            "from_unit": frm,
            "to_unit": to,
            "notes": _text(r.get("notes")),
        }
        placed = False
        for uid, role, other in ((frm, "from", to), (to, "to", frm)):
            if uid in by_id:
                other_name = by_id.get(other, {}).get("name", other)
                entry = dict(rel, role=role, counterpart=other, counterpart_name=other_name,
                             phrase=phrase_relation(rel["relation_type"], role, other_name))
                _bucket_for(r.get("phase_id"), by_id[uid]["grouping"]).append(entry)
                placed = True
        if not placed:
            unassigned["relations"].append(rel)

    for t in tasks:
        uid = _text(t.get("unit"))
        objectives = []
        for ref in (t.get("objective_refs") or []):
            if not isinstance(ref, dict):
                continue
            lid = _text(ref.get("loc_id"))
            objectives.append({
                "loc_id": lid,
                "name": loc_names.get(lid, ""),
                "description": _text(ref.get("description")),
            })
        conditions = t.get("conditions") or {}
        entry = {
            "task_id": _text(t.get("task_id")),
            "sequence": t.get("sequence"),
            "task_verb": _text(t.get("task_verb")),
            "task_type": _text(t.get("task_type")),
            "is_main_effort": bool(t.get("is_main_effort")),
            "supported_unit": _text(t.get("supported_unit")),
            "objectives": objectives,
            "time": t.get("time") or {},
            "on_order": bool(conditions.get("on_order")) if isinstance(conditions, dict) else False,
            "be_prepared": bool(conditions.get("be_prepared")) if isinstance(conditions, dict) else False,
            "purpose": _text(t.get("purpose")),
        }
        if uid in by_id:
            _bucket_for(t.get("phase_id"), by_id[uid]["tasks"]).append(entry)
            if entry["is_main_effort"]:
                by_id[uid]["is_main_effort"] = True
        else:
            unassigned["tasks"].append(dict(entry, unit=uid))

    for uid in order:
        for section in ("grouping", "tasks"):
            buckets = by_id[uid][section]
            # An empty throughout-bucket is noise; an empty phase bucket is information
            # ("this unit does nothing in phase 2"), so only the former is removed.
            if not buckets[ALL_PHASES]:
                buckets.pop(ALL_PHASES)
        by_id[uid]["tasks"] = {
            k: sorted(v, key=lambda x: (x["sequence"] is None, x["sequence"] or 0))
            for k, v in by_id[uid]["tasks"].items()
        }

    # Parents before children, so the printed view reads as a chain of command.
    def depth(uid: str, seen: frozenset = frozenset()) -> int:
        parent = by_id[uid]["parent_id"]
        if not parent or parent not in by_id or parent in seen:
            return 0
        return 1 + depth(parent, seen | {uid})

    # Positions are captured first: sort() empties the list as it works, so a key that read
    # order.index() would be looking at a list that no longer holds the item.
    original = {uid: i for i, uid in enumerate(order)}
    order.sort(key=lambda uid: (depth(uid), original[uid]))

    return {
        "doc_id": _text(doc.get("doc_id")),
        "phases": [{"phase_id": pid, "name": labels.get(pid, pid)} for pid in phase_ids],
        "phase_labels": labels,
        "units": [by_id[uid] for uid in order],
        "unassigned": {k: v for k, v in unassigned.items() if v},
    }


def render_text(view: Dict[str, Any]) -> str:
    """The same view as an indented outline, for the terminal and for eyeballing a run."""
    lines: List[str] = [f"{view.get('doc_id') or '(no doc_id)'}"]
    labels = view.get("phase_labels") or {}

    def phase_name(pid: str) -> str:
        return labels.get(pid, pid)

    for u in view.get("units") or []:
        flags = []
        if u["is_main_effort"]:
            flags.append("MAIN EFFORT")
        if u["is_attachment"]:
            flags.append("attached")
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        parent = f"  (under {u['parent_id']})" if u["parent_id"] else ""
        lines.append("")
        lines.append(f"{u['name']}  <{u['unit_id']}>  {u['echelon'] or '?'}{parent}{suffix}")

        for section in ("grouping", "tasks"):
            buckets = u.get(section) or {}
            if not any(buckets.values()):
                continue
            lines.append(f"  {section}:")
            for pid, items in buckets.items():
                if not items:
                    continue
                lines.append(f"    {phase_name(pid)}:")
                for it in items:
                    if section == "grouping":
                        if it.get("kind") == "standing":
                            bits = []
                            if it["parent_id"]:
                                bits.append(f"under {it['parent_name'] or it['parent_id']}")
                            if it["command_relationship"]:
                                bits.append(it["command_relationship"])
                            if it["support_relationship"]:
                                bits.append(f"support: {it['support_relationship']}")
                            if it["is_attachment"]:
                                bits.append("attached")
                            if it["specialisations"]:
                                bits.append("/".join(it["specialisations"]))
                            lines.append(f"      - {', '.join(bits)}")
                        else:
                            lines.append("      - " + phrase_relation(
                                it["relation_type"], it["role"], it["counterpart_name"]))
                    else:
                        objs = ", ".join(o["name"] or o["loc_id"] for o in it["objectives"] if o["name"] or o["loc_id"])
                        when = (it.get("time") or {}).get("raw") or (it.get("time") or {}).get("kind") or ""
                        bits = [b for b in (objs, when) if b]
                        extra = []
                        if it["on_order"]:
                            extra.append("on order")
                        if it["be_prepared"]:
                            extra.append("be prepared")
                        tail = f"  ({'; '.join(bits)})" if bits else ""
                        tag = f"  [{', '.join(extra)}]" if extra else ""
                        lines.append(f"      - {it['task_verb'] or '?'}{tail}{tag}")

    un = view.get("unassigned") or {}
    if un:
        lines.append("")
        lines.append("UNRESOLVED (references a unit that was never declared):")
        for t in un.get("tasks") or []:
            lines.append(f"  - task {t['task_id']} assigned to {t['unit'] or '(blank)'}")
        for r in un.get("relations") or []:
            lines.append(f"  - relation {r['relation_id']}: {r['from_unit'] or '(blank)'} -> {r['to_unit'] or '(blank)'}")

    return "\n".join(lines)
