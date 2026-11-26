"""Staged passes for the document, per-unit agents for the order of battle.

Measured separately, the staged strategy beats the per-unit one on every scored field, so
averaging them would only make things worse. The case for combining them is narrower and comes
from one observation on a large order:

    OO33, ten units          staged      per unit
    units found                   4            10
    tasks                         4            18
    phase on those tasks        yes          none

Staged holds the document together — it is the only strategy that produces mission, situation,
fires, sustainment and a phase timeline — but its single execution pass stops finding units once
an order has more than a handful. The per-unit agents scale with the order of battle and miss the
timeline entirely, because no one unit's paragraph says what the phases are.

So this is not a vote between two answers. Staged is the record; the per-unit pass is asked only
for what staged does not produce, and is handed staged's phase list so its tasks land on the same
timeline rather than floating free.

Merge rule, in one line: the staged record is authoritative and is never overwritten — the
per-unit pass may only fill what staged left empty or never mentioned.
"""
from __future__ import annotations

from typing import Any, Dict, List

from .logger import get_logger

logger = get_logger("hybrid")


def _text(v: Any) -> str:
    return str(v or "").strip()


def _phase_ids(doc: Dict[str, Any]) -> List[str]:
    return [_text(p.get("phase_id")) for p in (doc.get("phases") or [])
            if isinstance(p, dict) and _text(p.get("phase_id"))]


def _units(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [u for u in ((doc.get("grouping") or {}).get("units") or []) if isinstance(u, dict)]


def merge(staged: Dict[str, Any], unit_doc: Dict[str, Any]) -> Dict[str, Any]:
    """Fold the per-unit findings into the staged record without overwriting it."""
    out = staged
    grouping = out.setdefault("grouping", {})
    staged_units = {_text(u.get("unit_id")): u for u in _units(out)}
    added_units, enriched, added_tasks = [], 0, []

    # 1 · units the staged pass never found. Its own records stay exactly as they are; a unit
    #     it missed is added whole, which is where almost all the gain is on a large order.
    for u in _units(unit_doc):
        uid = _text(u.get("unit_id"))
        if not uid:
            continue
        if uid not in staged_units:
            staged_units[uid] = u
            added_units.append(uid)
            continue
        target = staged_units[uid]
        # command_relationship and support_relationship are deliberately NOT enriched. The
        # per-unit pass fills them with the other end of a relation and sometimes with whole
        # sentences — on BN_OPORD_EASY_2 it put 'B_Coy' on A_Coy's support_relationship, where
        # gold has nothing because the relationship belongs on the supporter, and elsewhere
        # 'B_Coy is attached to 12_Inf_Bn' into a field that holds an identifier. That was three
        # of twenty unit field errors, and all of them were the merge's own doing.
        #
        # The relation knowledge the per-unit pass genuinely contributes already has a home:
        # grouping.relations, which step 4 adds and which went through the four evidence gates
        # and the verification call. Smearing it into unit fields duplicates it with no gate and
        # no direction check, so these two fields keep whatever the staged pass decided.
        for field in ("parent_id", "unit_type", "echelon"):
            if not _text(target.get(field)) and _text(u.get(field)):
                target[field] = u[field]
                enriched += 1
    grouping["units"] = list(staged_units.values())

    # 2 · tasks, only for units the staged pass gave none. Where staged produced a task for a
    #     unit, its version wins: it carries the phase, and phase is what the per-unit pass
    #     cannot see. Adding a second task for the same unit would double-count the work.
    staged_tasks = [t for t in (out.get("tasks") or []) if isinstance(t, dict)]
    covered = {_text(t.get("unit")) for t in staged_tasks}
    for t in (unit_doc.get("tasks") or []):
        if isinstance(t, dict) and _text(t.get("unit")) and _text(t.get("unit")) not in covered:
            added_tasks.append(t)
    merged_tasks = staged_tasks + added_tasks

    # 3 · dependency fields the staged pass leaves empty on every run
    filled = 0
    by_unit_verb = {(_text(t.get("unit")), _text(t.get("task_verb"))): t
                    for t in (unit_doc.get("tasks") or []) if isinstance(t, dict)}
    for t in staged_tasks:
        src = by_unit_verb.get((_text(t.get("unit")), _text(t.get("task_verb"))))
        if not src:
            continue
        if not _text(t.get("supported_unit")) and _text(src.get("supported_unit")):
            t["supported_unit"] = src["supported_unit"]
            filled += 1
        tc, sc = t.setdefault("conditions", {}), (src.get("conditions") or {})
        for field in ("trigger", "end_state"):
            if not _text(tc.get(field)) and _text(sc.get(field)):
                tc[field] = sc[field]
                filled += 1

    for i, t in enumerate(merged_tasks, start=1):
        t["task_id"] = f"T{i}"
        t["sequence"] = i
    out["tasks"] = merged_tasks

    # 4 · relations. The staged pass has produced none on any run measured, so these are added
    #     outright; if it ever does produce some, its own are kept and these are discarded.
    staged_rel = [r for r in (grouping.get("relations") or []) if isinstance(r, dict)]
    unit_rel = [r for r in ((unit_doc.get("grouping") or {}).get("relations") or [])
                if isinstance(r, dict)]
    if not staged_rel and unit_rel:
        grouping["relations"] = unit_rel

    logger.info("Merge: +%d unit(s) %s, +%d task(s), %d field(s) enriched, %d relation(s)",
                len(added_units), added_units or "", len(added_tasks), enriched + filled,
                len(grouping.get("relations") or []))
    return out


# Whether to spend the per-unit supplement, which costs four to five minutes of model calls.
#
# This is a cost rule, not an accuracy rule, and the distinction matters because the first
# version of this constant claimed to be the latter on a measurement that did not hold up. The
# apparent accuracy regression on BN_OPORD_EASY_2 was traced to the scorer, not to the merge:
# removing everything the merge had added left the task score at 40% unchanged, while removing
# one reconnaissance task the staged pass itself invented on that run lifted it to 77%. The
# scorer joins tasks on positional task_id, so a single insertion misaligns every task after it.
#
# What is left is the honest reason: if the roster pass names no unit the staged pass missed,
# the supplement has nothing to contribute and should not be paid for. No tuned threshold.
SUPPLEMENT_MIN_EXTRA_UNITS = 1


def run_hybrid(text: str, doc_id: str = "opord_doc") -> Dict[str, Any]:
    """Staged first for the skeleton; per-unit agents only if staged looks short on units."""
    from .multicall import run_multicall_for_text
    from .unit_agents import discover_roster, run_unit_agents

    logger.info("Hybrid stage 1/3: staged passes")
    staged = run_multicall_for_text(text=text, doc_id=doc_id, save_artifacts=False)
    phases = _phase_ids(staged)
    logger.info("  staged gave %d unit(s), %d task(s), phases %s",
                len(_units(staged)), len(staged.get("tasks") or []), phases or "none")

    # The roster call still earns its place: on the large order staged found four units and the
    # roster pass found ten. Staged's units are merged in so neither list loses anything.
    logger.info("Hybrid stage 2/3: roster and per-unit agents")
    roster = discover_roster(text)
    seen = {_text(u.get("unit_id")) for u in roster}
    for u in _units(staged):
        uid = _text(u.get("unit_id"))
        if uid and uid not in seen:
            roster.append({k: u.get(k, "") for k in
                           ("unit_id", "name", "echelon", "unit_type", "parent_id")})
            seen.add(uid)
    extra = [u for u in roster if _text(u.get("unit_id")) not in
             {_text(x.get("unit_id")) for x in _units(staged)}]
    logger.info("  combined roster: %d unit(s); %d not in the staged record", len(roster), len(extra))

    if len(extra) < SUPPLEMENT_MIN_EXTRA_UNITS:
        logger.info("Staged already has every unit the roster found — returning it unchanged "
                    "rather than paying for a supplement with nothing to add")
        return staged

    logger.info("Staged is short %d unit(s) %s — running the per-unit supplement",
                len(extra), [_text(u.get("unit_id")) for u in extra])
    unit_doc = run_unit_agents(text, doc_id=doc_id, seed_roster=roster, phase_ids=phases)

    logger.info("Hybrid stage 3/3: merge")
    return merge(staged, unit_doc)
