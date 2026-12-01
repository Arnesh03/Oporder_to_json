"""
LLM_SERVING.timing
------------------
Stage 6: one timeline for the whole order.

A unit that is *supporting* another rarely carries its own DTG.  "Act as reserve
to B Company attack on Kigali East" states no time, because its time is B
Company's time.  Reading each task in isolation therefore leaves most rows blank
even though the order fully determines them - which is what the task table
showed before this module existed.

So after each task's own DTG is parsed, a supported unit's window is pushed onto
the units supporting it, and a task with neither its own DTG nor a sibling to
inherit from falls back to its phase's window.  Every derived time is labelled
with where it came from, so an inherited time is never mistaken for one the
order stated.

The rules, in force here:

* "by 0130 hrs" and "NLT" are **end deadlines** and never a start.
* When only a deadline is given, **no start is invented** to match it.
* A task with no DTG inherits the window of the unit named in RelatedTo, in the
  same phase, and is marked **ET** (estimated) rather than stated.
* Propagation runs **exactly twice**, so chains resolve but cannot loop.
* "Be prepared", "on orders" and "if assessed" tasks neither donate timing nor
  receive it - they are conditional, and a hard deadline would misrepresent them.
* An end earlier than its own start is discarded rather than shown.

Pure standard library.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .task_sync import (
    TIME_RE,
    _clean,
    _sort_key,
    is_contingency,
    parse_dtg,
)

#: The deck's rule: propagation runs exactly twice.
PROPAGATION_PASSES = 2


def _phase_of(row: Dict[str, Any]) -> Optional[int]:
    value = row.get("phaseno")
    return value if isinstance(value, int) and value > 0 else None


def _normalise_unit(name: str) -> str:
    """
    Compare unit names the way the order writes them.

    The same company appears as "B Coy" and "B Company" in one document, so a
    literal comparison would miss the sibling and leave the row blank.
    """
    text = _clean(name).lower()
    text = re.sub(r"\b(company|coy)\b", "coy", text)
    text = re.sub(r"\b(platoon|pl|pln)\b", "pl", text)
    text = re.sub(r"\b(battalion|bn)\b", "bn", text)
    text = re.sub(r"\b(brigade|bde)\b", "bde", text)
    text = re.sub(r"\b(regiment|regt)\b", "regt", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return " ".join(text.split())


def phase_windows(
    rows: List[Dict[str, Any]],
    phase_info: List[Dict[str, Any]],
    anchor: str,
) -> Dict[int, Dict[str, str]]:
    """
    The explicit bounds of each phase.

    Taken from Schema 3's own phase text first - "A and B companies will capture
    North and East respectively by 0130 hrs 11 Feb 25" bounds Phase 1 whatever
    the individual units say - and widened by any explicit task time in it.
    """
    windows: Dict[int, Dict[str, str]] = {}

    def widen(num: int, start: str, end: str) -> None:
        slot = windows.setdefault(num, {"start": "", "end": ""})
        if start and (not slot["start"] or _sort_key(start) < _sort_key(slot["start"])):
            slot["start"] = start
        if end and (not slot["end"] or _sort_key(end) > _sort_key(slot["end"])):
            slot["end"] = end

    for record in phase_info or []:
        num = record.get("PhNumer")
        if not isinstance(num, int) or num <= 0:
            continue
        text = _clean(record.get("Task"))
        if not text or not TIME_RE.search(text):
            continue
        parsed = parse_dtg(text, None, anchor)
        widen(num, parsed["startTime"], parsed["endTime"])

    for row in rows:
        num = _phase_of(row)
        # A conditional task does not define the phase it sits in.
        if num is None or row.get("isCtgcy"):
            continue
        if row.get("syncedFrom", "").startswith("Explicit"):
            widen(num, row.get("startTime", ""), row.get("endTime", ""))

    return windows


def _inherit(row: Dict[str, Any], donor: Dict[str, Any], label: str) -> bool:
    """Copy a donor's bounds onto a row that has none. Returns True if changed."""
    changed = False
    if not row.get("endTime") and donor.get("endTime"):
        row["endTime"] = donor["endTime"]
        row["endText"] = donor["endTime"]
        # ET - estimated from the supported unit, not stated for this one.
        row["endType"] = "ET"
        changed = True
    if not row.get("startTime") and donor.get("startTime"):
        row["startTime"] = donor["startTime"]
        row["startText"] = donor["startTime"]
        row["startType"] = "ET"
        changed = True
    if changed:
        row["syncedFrom"] = label
        # The UI's ``timingType`` is the *start* qualifier.  Inheriting a
        # sibling's end says nothing about when this task starts, so the start
        # slot mirrors startType and stays empty unless a start was inherited
        # too - otherwise every supporting unit showed "ET" above a blank start
        # time, and "ET" twice down the Time column.
        row["timingType"] = row.get("startType") or ""
    return changed


def apply_timing(
    rows: List[Dict[str, Any]],
    phase_info: List[Dict[str, Any]],
    anchor: str = "",
) -> Dict[str, Any]:
    """
    Fill in every task time the order determines, and label each one.

    Mutates ``rows`` in place and returns a summary of what it did, so the UI
    can say how many times were stated outright and how many were derived.
    """
    windows = phase_windows(rows, phase_info, anchor)

    # Index the rows that can donate: an explicit time, not conditional.
    def donors_for(unit: str, phase: Optional[int]) -> List[Dict[str, Any]]:
        key = _normalise_unit(unit)
        return [
            r
            for r in rows
            if _normalise_unit(r.get("asltUnit", "")) == key
            and _phase_of(r) == phase
            and not r.get("isCtgcy")
            and (r.get("endTime") or r.get("startTime"))
        ]

    inherited_sibling = 0
    inherited_phase = 0

    for _pass in range(PROPAGATION_PASSES):
        for row in rows:
            # Conditional tasks neither donate nor receive timing.
            if row.get("isCtgcy"):
                continue
            if row.get("endTime") or row.get("startTime"):
                continue

            phase = _phase_of(row)
            related = _clean(row.get("resUnit"))

            # 1. The unit this task supports, in the same phase.
            if related:
                candidates = donors_for(related, phase)
                if candidates:
                    donor = min(
                        candidates,
                        key=lambda r: _sort_key(r.get("endTime") or r.get("startTime") or ""),
                    )
                    if _inherit(row, donor, f"Sibling ({_clean(donor['asltUnit'])})"):
                        inherited_sibling += 1
                        continue

            # 2. Otherwise the phase's own window.
            if phase is not None and phase in windows:
                window = windows[phase]
                if window.get("end") or window.get("start"):
                    if _inherit(
                        row,
                        {"endTime": window.get("end", ""), "startTime": window.get("start", "")},
                        f"Phase {phase} window",
                    ):
                        inherited_phase += 1

    # Sanity: an end before its own start is not a window, it is a parse error.
    discarded = 0
    for row in rows:
        start, end = row.get("startTime"), row.get("endTime")
        if start and end and _sort_key(end) < _sort_key(start):
            row["endTime"] = ""
            row["endText"] = ""
            row["endType"] = ""
            row["syncedFrom"] = f"{row.get('syncedFrom', '')} (end before start - discarded)".strip()
            discarded += 1

    explicit = sum(1 for r in rows if str(r.get("syncedFrom", "")).startswith("Explicit"))
    timed = sum(1 for r in rows if r.get("startTime") or r.get("endTime"))
    untimed = [
        {
            "unit": r.get("asltUnit"),
            "task": r.get("task"),
            "phase": r.get("phaseno"),
            "why": r.get("syncedFrom") or "No DTG in source",
        }
        for r in rows
        if not (r.get("startTime") or r.get("endTime"))
    ]

    return {
        "phaseWindows": {str(k): v for k, v in sorted(windows.items())},
        "explicit": explicit,
        "inheritedFromSibling": inherited_sibling,
        "inheritedFromPhase": inherited_phase,
        "discardedEndBeforeStart": discarded,
        "timed": timed,
        "untimed": len(untimed),
        "untimedDetail": untimed,
        "passes": PROPAGATION_PASSES,
    }
