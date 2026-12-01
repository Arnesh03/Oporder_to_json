"""
LLM_SERVING.task_sync
---------------------
Adapter between the multi-agent unit pipeline and the Wargaming UI.

The orchestrator returns a ``MasterAgentRegistry``; ``registry.to_dict()`` gives
the five schemas plus the agent rows, the communication topology and the sibling
audit trail.  The UI, however, consumes a single ``TaskSyncData`` object: canonical
tasks grouped by phase, each phase carrying its window, its objectives, a label
and a colour.  This module performs that conversion, and nothing else.

Three rules govern the translation:

1. **Nothing is invented.**  A field the pipeline left null arrives at the UI
   empty.  In particular, when a task carries only a deadline ("by 0130 hrs"),
   no start time is fabricated to match it.
2. **Every derived value is labelled.**  Each row carries ``syncedFrom`` saying
   where its timing came from, so a reviewer can tell an explicit DTG from an
   unparsed one.
3. **The colour palette is fixed** and identical to the one the UI's own
   client-side extractor uses, so the two paths are visually interchangeable.

Pure standard library: this module must stay importable on an air-gapped host
with no third-party packages installed.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Fixed phase palette - identical to colorPalette in the UI's taskSyncExtractor
# ---------------------------------------------------------------------------
PHASE_PALETTE: List[str] = ["#d946ef", "#3b82f6", "#10b981", "#f59e0b", "#8b5cf6"]

# Qualifiers that describe when something *starts*.  The UI's start slot may only
# ever carry one of these; a deadline qualifier (NLT, By, To) belongs in endType.
START_QUALIFIERS = {"ST", "NB", "NET", "H HR", "FROM", "ON ORDER"}

MONTHS: Dict[str, int] = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
MONTH_ALT = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"

# Timing qualifiers, ordered most specific first.  Order is load-bearing: the
# negated forms must be tested before the bare ones, or "NOT BEFORE last light"
# matches the END pattern for "before" and an infiltration start is recorded as
# a deadline.  "by" and "NLT" are deadlines and never a start - see rule 1.
QUALIFIERS: Tuple[Tuple[str, str, str], ...] = (
    # negated / compound forms first
    (r"\bearliest\s+by\s+no[t]?\s+later\s+than\b", "end", "NLT"),
    (r"\bebnlt\b", "end", "NLT"),
    (r"\bno[t]?\s+later\s+than\b", "end", "NLT"),
    (r"\bno[t]?\s+earlier\s+than\b", "start", "NET"),
    (r"\bno[t]?\s+before\b", "start", "NB"),
    (r"\bwith\s+effect\s+from\b", "start", "ST"),
    # bare forms
    (r"\bnlt\b", "end", "NLT"),
    (r"\bnet\b", "start", "NET"),
    (r"\bnb\b", "start", "NB"),
    (r"\bby\b", "end", "NLT"),
    (r"\bbefore\b", "end", "NLT"),
    (r"\buntil\b", "end", "ET"),
    (r"\bup\s*to\b", "end", "ET"),
    (r"\bcommenc\w*\b", "start", "ST"),
    (r"\bw\.?e\.?f\.?\b", "start", "ST"),
    (r"\bfrom\b", "start", "ST"),
    (r"\bat\b", "start", "ST"),
    (r"\bon\b", "start", "ST"),
)

# A clock time is four digits in 0000-2359.  Anything else - a year, a grid, a
# quantity - is not a time, whatever it looks like.
TIME_RE = re.compile(r"\b((?:[01]\d|2[0-3])[0-5]\d)\s*(?:z|hrs?|hours?)?\b", re.I)

# A task carrying any of these never donates timing to the plan (deck rule).
CONTINGENCY_MARKERS: Tuple[str, ...] = (
    "be prepared",
    "be prep",
    "on order",
    "on orders",
    "if assessed",
    "if required",
    "if ordered",
    "contingency",
    "as required",
    "should the situation",
)


# ---------------------------------------------------------------------------
# DTG parsing
# ---------------------------------------------------------------------------
def _norm_year(raw: Optional[str]) -> str:
    if not raw:
        return ""
    digits = re.sub(r"\D", "", raw)
    return digits[-2:] if len(digits) >= 2 else digits


def _canonical(day: str, hhmm: str, mon: str, yy: str) -> str:
    """Canonical military DTG: ``DDHHMM MON YY``."""
    if not hhmm:
        return ""
    dd = day.zfill(2) if day else ""
    core = f"{dd}{hhmm}" if dd else hhmm
    tail = " ".join(p for p in (mon, yy) if p)
    return f"{core} {tail}".strip()


def _sort_key(canonical: str) -> Tuple[int, int, int, int]:
    """Comparable key for a canonical DTG; unparseable values sort last."""
    m = re.match(r"^(\d{2})(\d{4})(?:\s+([A-Z]{3}))?(?:\s+(\d{2}))?$", canonical.strip())
    if not m:
        return (9999, 99, 99, 9999)
    day, hhmm, mon, yy = m.group(1), m.group(2), m.group(3) or "", m.group(4) or ""
    return (
        int(yy) if yy else 0,
        MONTHS.get(mon, 0),
        int(day),
        int(hhmm),
    )


def is_contingency(*texts: Optional[str]) -> bool:
    blob = " ".join(t for t in texts if t).lower()
    return any(marker in blob for marker in CONTINGENCY_MARKERS)


def parse_dtg(
    raw: Optional[str],
    timing_type: Optional[str] = None,
    anchor_mon_yr: str = "",
    task_text: Optional[str] = None,
) -> Dict[str, str]:
    """
    Turn one DTG string into explicit start/end fields.

    Returns a dict with ``timingType``, ``startType``, ``startTime``, ``endType``,
    ``endTime``, ``startText``, ``endText`` and ``syncedFrom``.  Whatever cannot
    be resolved deterministically is left empty and ``syncedFrom`` says why - the
    caller never receives a guess dressed up as a reading.
    """
    # ``timing_type`` is the canonical TimingType attribute: it describes the DTG
    # the order actually stated, deadline or start alike.  The UI's ``timingType``
    # is a different thing - the *start* qualifier, sitting above ``startTime`` in
    # the Time cell with ``endType`` below it.  Seeding the start slot with a
    # deadline qualifier made every "by 0100 hrs" row render a start deadline the
    # order never gave, and print the same qualifier twice down the column.  Only
    # a start-flavoured canonical value belongs here.
    seed = (timing_type or "").strip()
    out = {
        "timingType": seed if seed.upper() in START_QUALIFIERS else "",
        "startType": "",
        "startTime": "",
        "endType": "",
        "endTime": "",
        "startText": "",
        "endText": "",
        "syncedFrom": "",
    }

    if not raw or not str(raw).strip():
        out["syncedFrom"] = "No DTG in source"
        return out

    text = str(raw).strip()
    low = text.lower()

    # "Be prepared" / "on orders" tasks never donate timing.
    if is_contingency(task_text, text):
        out["timingType"] = "On Order"
        out["startText"] = text
        out["syncedFrom"] = "Contingency task - timing withheld"
        return out

    # --- the date, if the string carries one -------------------------------
    # The date is then blanked out (spaces, so offsets stay valid) before the
    # clock-time scan: in "last light 10 Feb 2025 hrs" the year would otherwise
    # read as 20:25.
    mon, yy, day = "", "", ""
    scan = text
    date_m = re.search(rf"\b(\d{{1,2}})\s+{MONTH_ALT}\s*(\d{{2,4}})?", text, re.I)
    if date_m:
        day = date_m.group(1)
        mon = date_m.group(2)[:3].upper()
        yy = _norm_year(date_m.group(3))
        scan = text[: date_m.start()] + " " * (date_m.end() - date_m.start()) + text[date_m.end():]
    if not yy and anchor_mon_yr:
        parts = anchor_mon_yr.split()
        if not mon and parts:
            mon = parts[0][:3].upper()
        if len(parts) > 1:
            yy = parts[-1]

    # --- the clock time, if any -------------------------------------------
    time_m = TIME_RE.search(scan)
    light_m = re.search(r"\b(first|last)\s+light\b", text, re.I)

    # --- which qualifier governs? -----------------------------------------
    head = low[: time_m.start()] if time_m else (low[: light_m.start()] if light_m else low)

    end_type, start_type = "", ""
    for pat, kind, canon in QUALIFIERS:
        if re.search(pat, head):
            if kind == "end":
                end_type = canon
            else:
                start_type = canon
            break

    # The declared TimingType only breaks a tie; a qualifier in the text wins,
    # because the text is the source and TimingType is the model's label for it.
    if not end_type and not start_type:
        declared = (timing_type or "").strip().upper()
        if declared in ("NLT", "BY", "ET"):
            end_type = "ET" if declared == "ET" else "NLT"
        elif declared in ("NET", "NB", "ST", "H HR", "H-HOUR", "DTG"):
            start_type = "ST" if declared == "DTG" else declared
        else:
            start_type = "ST"

    # --- emit --------------------------------------------------------------
    if light_m and not time_m:
        # "last light 10 Feb 25" carries no clock time.  Rule 1: do not invent
        # one.  Keep the human-readable qualifier so the cell is not blank.
        phrase = light_m.group(0).lower()
        label = f"{phrase} {day} {mon} {yy}".strip() if day else phrase
        if end_type:
            out["endType"], out["endText"] = end_type, label
        else:
            out["startType"], out["startText"] = start_type or "NB", label
        out["timingType"] = out["startType"]
        out["syncedFrom"] = "Textual DTG (no clock time in source)"
        return out

    if not time_m:
        out["startText"] = text
        out["syncedFrom"] = "Unparsed DTG"
        return out

    canonical = _canonical(day, time_m.group(1), mon, yy)
    if end_type:
        out["endType"] = end_type
        out["endTime"] = canonical
        out["endText"] = canonical
        # Rule 1: a deadline on its own does not imply a start, so the start
        # qualifier stays empty rather than echoing the deadline's.
        out["syncedFrom"] = "Explicit DTG (deadline only)"
    else:
        out["startType"] = start_type or "ST"
        out["startTime"] = canonical
        out["startText"] = canonical
        out["timingType"] = out["startType"]
        out["syncedFrom"] = "Explicit DTG"
    return out


def resolve_anchor(registry: Dict[str, Any]) -> str:
    """The order's anchor ``MON YY``, taken from the first dated record found."""
    blobs: List[str] = []
    for rec in registry.get("prelim_ops_info") or []:
        blobs.append(str(rec.get("DTG") or ""))
    for rec in registry.get("flat_tasks") or []:
        blobs.append(str(rec.get("DTG") or ""))
    blobs.append(str(registry.get("general_concept_text") or "")[:4000])
    for blob in blobs:
        m = re.search(rf"\b\d{{1,2}}\s+{MONTH_ALT}\s*(\d{{2,4}})?", blob, re.I)
        if m:
            mon = m.group(1)[:3].upper()
            yy = _norm_year(m.group(2))
            return f"{mon} {yy}".strip()
    return ""


# ---------------------------------------------------------------------------
# Row and phase construction
# ---------------------------------------------------------------------------
def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("none", "null", "not available", "n/a") else text


def _task_desc(row: Dict[str, Any]) -> str:
    """A one-line human reading of the row, assembled only from its own fields."""
    task = _clean(row.get("Task"))
    obj = _clean(row.get("Objective"))
    rel = _clean(row.get("RelatedTo"))
    purpose = _clean(row.get("RelatedToPurpose"))
    parts: List[str] = []
    if task:
        parts.append(task)
    if obj and obj.lower() not in task.lower():
        parts.append(obj)
    head = " ".join(parts)
    if rel and purpose:
        head = f"{head} (supports {rel}: {purpose})".strip()
    elif rel:
        head = f"{head} (supports {rel})".strip()
    return head


def build_row(
    index: int,
    row: Dict[str, Any],
    issuing_unit: str,
    anchor_mon_yr: str,
    edits_by_unit: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """One canonical task -> one UI TaskSync row, with its provenance attached."""
    task_text = _clean(row.get("Task"))
    timing = parse_dtg(
        row.get("DTG"),
        _clean(row.get("TimingType")),
        anchor_mon_yr,
        task_text,
    )
    unit = _clean(row.get("UnitName"))

    # Which of this row's fields were written by a sibling agent and committed?
    # An edit belongs to this row only if the row still carries the value the
    # orchestrator committed - the same unit may hold several tasks.
    verified: List[Dict[str, Any]] = []
    for e in edits_by_unit.get(unit.lower(), []):
        field = e.get("field_name") or ""
        new_val = _clean(e.get("new_value"))
        if new_val and new_val == _clean(row.get(field)):
            verified.append(
                {
                    "field": field,
                    "from": e.get("old_value"),
                    "to": e.get("new_value"),
                    "by": e.get("sibling_unit"),
                    "status": e.get("verification_status"),
                    "reason": e.get("reason"),
                    # The pipeline logs every field a sibling proposed, including
                    # ones that restated the value already there.  Say which is
                    # which rather than presenting a no-op as a correction.
                    "changedValue": _clean(e.get("old_value")) != new_val,
                }
            )

    return {
        "id": f"task-{index}",
        # 2. UnitName
        "asltUnit": unit,
        # 4. Related from - the parent formation when the order does not name one
        "relatedFrom": _clean(row.get("RelatedFrom")) or issuing_unit,
        # 11. Formation
        "formation": _clean(row.get("Formation")),
        # 3. Task
        "task": task_text,
        # 7. Objective
        "objective": _clean(row.get("Objective")),
        "taskDesc": _task_desc(row),
        "isCtgcy": is_contingency(task_text, _clean(row.get("Remarks")), _clean(row.get("TimingType"))),
        # 5. RelatedTo
        "resUnit": _clean(row.get("RelatedTo")),
        # 6. RelatedToPurpose
        "relatedToPurpose": _clean(row.get("RelatedToPurpose")),
        "fireUnit": "",
        # 12. StartLoc
        "startLoc": _clean(row.get("StartLoc")),
        # 8. TimingType
        "timingType": timing["timingType"],
        # 9. DTG -> start
        "startTime": timing["startTime"],
        "endType": timing["endType"],
        "endTime": timing["endTime"],
        "east": "",
        "north": "",
        # 10. Success Signal
        "successSignal": _clean(row.get("SuccessSignal")),
        # 13. Remarks
        "remarks": _clean(row.get("Remarks")),
        "execCode": "",
        # ---- provenance: additive, ignored by any older consumer ----------
        "phaseno": row.get("Phaseno"),
        "dtgRaw": _clean(row.get("DTG")),
        "startType": timing["startType"],
        "startText": timing["startText"],
        "endText": timing["endText"],
        "syncedFrom": timing["syncedFrom"],
        "peerVerified": verified,
    }


# Canonical tactical verbs, checked in this order so that a label naming two
# actions resolves the same way every run.  Mirrors inferPhaseTaskVerb in the
# UI's own extractor, so server and client fallback agree on the phase verb.
VERB_ORDER: Tuple[Tuple[str, str], ...] = (
    (r"\bestablish\w*\b|\bbridgehead\b|\bfoothold\b", "Establish"),
    (r"\bcaptur\w*\b|\bseiz\w*\b", "Capture"),
    (r"\bisolat\w*\b", "Isolate"),
    (r"\binvest\w*\b", "Invest"),
    (r"\bbreach\w*\b|\bdemolish\w*\b|\bdestroy\w*\b", "Demolish"),
    (r"\binfiltrat\w*\b", "Infiltrate"),
    (r"\binduct\w*\b", "Induct"),
    (r"\breserve\b", "Act as reserve"),
    (r"\bfirebase\b|\bfirm\s*base\b", "Provide Firebase"),
    (r"\battack\w*\b|\bassault\w*\b|\bsecur\w*\b", "Attack"),
    (r"\bdefend\w*\b|\bhold\b", "Defend"),
    (r"\bmov\w*\b|\badvanc\w*\b|\bprogress\w*\b", "Move"),
)


def _verb_from_text(text: str) -> str:
    """The governing tactical verb of a phase label, by fixed precedence."""
    low = (text or "").lower()
    for pattern, verb in VERB_ORDER:
        if re.search(pattern, low):
            return verb
    return ""


def _phase_verb(label: str, rows: List[Dict[str, Any]]) -> str:
    """
    The phase's verb, preferring Schema 3's own label over a vote of unit tasks.

    The label is the PhasingAgent's reading of the whole phase, so it outranks a
    tally of subordinate verbs.  The tally is only a fallback, and it breaks ties
    alphabetically rather than by set-iteration order, so the value is stable
    across runs.
    """
    from_label = _verb_from_text(label)
    if from_label:
        return from_label
    verbs = sorted(r["task"] for r in rows if r.get("task") and not r.get("isCtgcy"))
    if not verbs:
        return ""
    best = max(sorted(set(verbs)), key=lambda v: (verbs.count(v), [-ord(c) for c in v]))
    return best


def read_section(raw_text: str, heading: str) -> str:
    """
    The body of one OPORD paragraph, by heading.

    A heading sits alone on its line, optionally numbered; the body runs to the
    next such heading.  Used for MISSION and Own, which carry the order's
    overall bounds, and by the MetaData scrape.
    """
    if not raw_text:
        return ""
    m = re.search(
        rf"^[ \t]*(?:\d\.?[ \t]*)?{heading}[ \t]*:?[ \t]*$\n"
        r"([\s\S]{0,1500}?)"
        r"(?=^[ \t]*(?:\d\.?[ \t]*)?[A-Z][A-Za-z \&]{2,}[ \t]*:?[ \t]*$|\Z)",
        raw_text,
        re.I | re.M,
    )
    return m.group(1).strip() if m else ""


def resolve_overall_window(raw_text: str, anchor_mon_yr: str = "") -> Dict[str, str]:
    """
    The operation's own bounds, read from the MISSION and Own paragraphs.

    The mission statement is the authoritative overall bound - it is the one
    sentence that states what the whole order must achieve and by when - so it
    outranks the widest task window.  Each bound is returned with the paragraph
    it came from, and an absent bound stays empty.
    """
    out = {"from": "", "to": "", "fromSource": "", "toSource": ""}
    if not raw_text:
        return out

    mission = read_section(raw_text, "MISSION")
    own = read_section(raw_text, "Own") or read_section(raw_text, "SITUATION")

    for text, source in ((mission, "Mission"), (own, "Own")):
        if not text:
            continue
        for line in text.splitlines():
            if not TIME_RE.search(line):
                continue
            parsed = parse_dtg(line, None, anchor_mon_yr)
            if parsed["endTime"] and not out["to"]:
                out["to"], out["toSource"] = parsed["endTime"], source
            if parsed["startTime"] and not out["from"]:
                out["from"], out["fromSource"] = parsed["startTime"], source
    return out


PHASE_HEADING_RE = re.compile(r"^\s*(?:Phase|Ph)\s*[-.]?\s*(\d+)\b", re.I)

#: Group for tasks the order states without a phase.  Not a phase number, and
#: deliberately not a colour from the phase palette, so it cannot be mistaken
#: for one.
UNPHASED_ID = 0
UNPHASED_COLOR = "#64748b"


def find_source_line(task: Dict[str, Any], unit_slice: Dict[str, Any]) -> str:
    """
    The line of the unit's own order that produced this task.

    The agents normalise a task to a canonical verb, so "Be prepared to capture
    Kigali West if assessed to be not strongly held" arrives as ``Task:
    "Capture"`` - and every trace of its being conditional is gone from the
    fields.  Going back to the source line recovers that, and is also what lets
    a row be checked against the text it claims to come from.

    Lines are scored on verb, objective and phase together rather than matched
    on any one of them: a unit can have two tasks sharing a verb, and two
    sharing an objective.  "Induct D Company for attack on Kigali West" and
    "Be prepared to capture Kigali West if assessed" differ only in the verb,
    so objective-alone matching picks the wrong one and imports the wrong
    conditionality.
    """
    text = (unit_slice or {}).get("tasks_text") or ""
    if not text:
        return ""

    objective = _clean(task.get("Objective")).lower()
    verb = _clean(task.get("Task")).lower()
    verb_head = verb.split()[0] if verb else ""
    phase = task.get("Phaseno")

    best_line, best_score = "", 0
    current_phase: Optional[int] = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading = PHASE_HEADING_RE.match(line)
        if heading:
            current_phase = int(heading.group(1))
        low = line.lower()

        score = 0
        if verb_head and verb_head in low:
            score += 2
        if objective and objective in low:
            score += 2
        if score and isinstance(phase, int) and current_phase == phase:
            score += 1

        if score > best_score:
            best_line, best_score = line, score

    # A single weak signal is not an identification.
    return best_line if best_score >= 2 else ""


PHASE_PREFIX = re.compile(r"^\s*phase\s+\d+\s*[.:]?\s*", re.I)
CONTINGENCY_OPENER = re.compile(
    r"^\s*(?:be\s+prepared\s+to|on\s+orders?\s+to|on\s+order\s+to|if\s+ordered\s+to)\s+", re.I
)
CONDITION_TAIL = re.compile(r"\s+if\s+assessed\b.*$|\s+if\s+ordered\b.*$", re.I)
OBJ_TIMING_CLAUSE = re.compile(
    r"\b(?:no[t]?\s+later\s+than|nlt|no[t]?\s+before|earliest\s+by|by|before)\b"
    r"(?:\s+(?:last|first)\s+light)?"
    r"(?:\s+(?:on\s+)?\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})?"
    r"(?:\s+\d{3,4}\s*(?:hrs?|hours?|z)?)?"
    r"(?:\s+(?:on\s+)?\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})?"
    r"(?:\s*hrs?\b)?",
    re.I,
)
OBJ_PLACE_PREP = re.compile(r"\b(?:at|on|to|into|towards?)\s+", re.I)
OBJ_LEAD_PREP = re.compile(r"^\s*(?:to|at|on|for|of|into|towards?)\s+", re.I)
OBJ_TRAIL = re.compile(r"[\s.,;:]+$")


def recover_objective(task: Dict[str, Any], source_line: str) -> Tuple[str, str]:
    """
    Rebuild a missing ``Objective`` from the line the order actually wrote.

    The model returns the objective for a plainly-worded task but leaves it null
    in two shapes OO33 contains: when the objective trails a timing clause
    ("Infiltrate NOT BEFORE last light 10 Feb 2025 hrs to selected rendezvous
    (RV)") and when it sits behind a contingency opener ("Be prepared to engage
    oncoming enemy armour and any counterattack force").  Both are recoverable
    from the row's own source line without asking the model again.

    The line is stripped of its phase prefix, contingency opener, trailing
    condition and timing clause; what follows the task's verb is read, and
    within that the phrase after the last place-introducing preposition - the
    objective is the place the task acts on, so "roadblock at Flats" gives Flats
    and "reserve to B Company attack on Kigali East" gives Kigali East.

    Returns ``(objective, how)``; ``how`` is empty when nothing was recovered,
    so a recovered value is never mistaken for an extracted one.
    """
    verb = _clean(task.get("Task"))
    if not source_line or not verb:
        return "", ""

    text = PHASE_PREFIX.sub("", source_line.strip())
    text = CONTINGENCY_OPENER.sub("", text)
    text = CONDITION_TAIL.sub("", text)
    text = OBJ_TIMING_CLAUSE.sub(" ", text)

    words = [w for w in re.split(r"\s+", verb.strip()) if w]
    match = None
    for count in range(len(words), 0, -1):
        pattern = r"\b" + r"\s+".join(re.escape(w) for w in words[:count]) + r"\w*\b"
        match = re.search(pattern, text, re.I)
        if match:
            break
    if not match:
        return "", ""

    rest = text[match.end():]
    last = None
    for found in OBJ_PLACE_PREP.finditer(rest):
        last = found
    if last:
        rest = rest[last.end():]
    rest = OBJ_LEAD_PREP.sub("", rest)
    rest = OBJ_TRAIL.sub("", rest).strip()
    rest = re.sub(r"\s{2,}", " ", rest)
    if len(rest) < 3:
        return "", ""
    return rest, "recovered from the task's own source line"


def recover_phase(task: Dict[str, Any], unit_slice: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """
    Rebuild a missing ``Phaseno`` by walking the unit's own task lines.

    The model is asked for an integer phase, but when a unit's slice carries no
    phase heading there is nothing for it to read and it correctly returns null.
    Where the headings *are* present, the phase is recoverable without asking
    the model again: track the current heading down the slice and attribute each
    task to the heading above it.

    Returns ``(phase, how)``; ``how`` is empty when nothing was recovered, so a
    recovered value is never indistinguishable from an extracted one.
    """
    text = (unit_slice or {}).get("tasks_text") or (unit_slice or {}).get("raw_text") or ""
    if not text:
        return None, ""

    objective = _clean(task.get("Objective")).lower()
    verb = _clean(task.get("Task")).lower()
    # The first word of the verb carries the match; "Establish Roadblock" should
    # still match a source line reading "Establish roadblock at Flats".
    verb_head = verb.split()[0] if verb else ""

    current: Optional[int] = None
    for line in text.splitlines():
        heading = PHASE_HEADING_RE.match(line)
        if heading:
            current = int(heading.group(1))
            # A heading line may carry the task itself ("Phase 1. Capture ...").
            remainder = line[heading.end():].lower()
        else:
            remainder = line.lower()

        if current is None or not remainder.strip():
            continue
        if objective and objective in remainder:
            return current, f"Recovered from the '{line.strip()[:40]}' line"
        if verb_head and verb_head in remainder:
            return current, f"Recovered from the '{line.strip()[:40]}' line"

    return None, ""


def _phase_labels(registry: Dict[str, Any]) -> Tuple[Dict[int, str], List[str]]:
    """Phase labels keyed by number, plus the unnumbered phase mandates."""
    labels: Dict[int, str] = {}
    mandates: List[str] = []
    for rec in registry.get("phase_info") or []:
        num = rec.get("PhNumer")
        text = _clean(rec.get("Task"))
        if not text:
            continue
        if isinstance(num, int) and num > 0:
            labels.setdefault(num, text)
        else:
            mandates.append(text)
    return labels, mandates


def build_task_sync(
    registry: Dict[str, Any],
    plan_name: Optional[str] = None,
    raw_text: str = "",
) -> Dict[str, Any]:
    """``registry.to_dict()`` -> the UI's ``TaskSyncData``."""
    issuing_unit = _clean(registry.get("issuing_unit_name"))
    anchor = resolve_anchor(registry)
    flat = list(registry.get("flat_tasks") or [])
    labels, mandates = _phase_labels(registry)

    # Sibling-verified edits, indexed by the unit whose row they changed.
    edits_by_unit: Dict[str, List[Dict[str, Any]]] = {}
    for entry in registry.get("sibling_audit_trail") or []:
        if entry.get("verification_status") == "APPROVED_AND_COMMITTED":
            key = _clean(entry.get("requesting_unit")).lower()
            edits_by_unit.setdefault(key, []).append(entry)

    rows = [
        build_row(i, r, issuing_unit, anchor, edits_by_unit)
        for i, r in enumerate(flat)
    ]

    # Phase recovery.  A task whose phase the model left null is re-attributed
    # by walking its own unit's task lines; where the slice carries no phase
    # heading there is nothing to recover and the task stays unphased, which the
    # UI shows in its own labelled group rather than dropping.
    units_by_id: Dict[str, Dict[str, Any]] = registry.get("units") or {}
    slices_by_name: Dict[str, Dict[str, Any]] = {
        _clean(u.get("unit_name")).lower(): u for u in units_by_id.values() if isinstance(u, dict)
    }
    for row, source in zip(rows, flat):
        unit_slice = slices_by_name.get(row["asltUnit"].lower())
        if not unit_slice:
            continue

        # Tie the row back to the line it came from.  This both recovers the
        # conditional wording the canonical verb threw away, and shows whether
        # the row is grounded in the unit's own text at all.
        line = find_source_line(source, unit_slice)
        row["sourceLine"] = line
        has_task_text = bool((unit_slice.get("tasks_text") or "").strip())

        if line and is_contingency(line):
            # "Be prepared to capture X if assessed..." reduces to Task:
            # "Capture"; without the source line it would read as a firm task
            # and collect a deadline it was never given.
            row["isCtgcy"] = True
            row["syncedFrom"] = "Contingency task - timing withheld"
            row["endTime"] = row["endText"] = row["endType"] = ""
            row["startTime"] = row["startText"] = ""

        if not has_task_text:
            # The unit's slice holds grouping only. Anything attributed to it
            # as a task did not come from its task lines.
            row["grounded"] = False
            row["groundedNote"] = (
                f"{row['asltUnit']} has no task lines in the order - only grouping. "
                "This row is not grounded in the unit's own tasking text."
            )
        elif not line:
            row["grounded"] = False
            row["groundedNote"] = "No line in the unit's task text matches this task."
        else:
            row["grounded"] = True

        # An objective the model left null is often still in the line it came
        # from; recover it deterministically rather than re-prompting.
        if not row.get("objective") and line:
            found, how = recover_objective(source, line)
            if found:
                row["objective"] = found
                row["objectiveRecovered"] = True
                row["objectiveRecoveredHow"] = how
                # build_payload serves registry["flat_tasks"], whose dicts are
                # these same objects, so writing back keeps the canonical record
                # and the UI payload saying the same thing.  The value is taken
                # verbatim from the order's own line, and the row carries
                # objectiveRecovered so it stays distinguishable from an
                # extracted one.
                source["Objective"] = found

        if isinstance(row.get("phaseno"), int) and row["phaseno"] > 0:
            continue
        recovered, how = recover_phase(source, unit_slice)
        if recovered:
            row["phaseno"] = recovered
            row["phaseRecovered"] = True
            row["phaseRecoveredHow"] = how

    # Output filter: a task with a null or zero phase does not reach the tasking
    # table.  It is counted, not silently dropped.
    # Stage 6: push a supported unit's window onto the units supporting it, and
    # fall back to the phase window.  Without this most rows stay blank, because
    # a supporting task states no time of its own - its time is the time of the
    # unit it supports.  Imported here to keep the two modules' imports one-way.
    from .timing import apply_timing

    timing_summary = apply_timing(rows, registry.get("phase_info") or [], anchor)

    # A SiblingAuditRecord names the unit and the field, but not the task, so an
    # edit cannot be tied to one row when a unit holds two tasks whose field
    # carries the same committed value.  Flag those instead of implying that one
    # logged change was two.  The authoritative count stays the audit trail's.
    signature_hits: Dict[Tuple[str, str, str], int] = {}
    for r in rows:
        for v in r["peerVerified"]:
            key = (r["asltUnit"].lower(), str(v["field"]), _clean(v["to"]))
            signature_hits[key] = signature_hits.get(key, 0) + 1
    for r in rows:
        for v in r["peerVerified"]:
            key = (r["asltUnit"].lower(), str(v["field"]), _clean(v["to"]))
            v["ambiguousRow"] = signature_hits.get(key, 0) > 1

    def has_phase(r: Dict[str, Any]) -> bool:
        return isinstance(r.get("phaseno"), int) and r["phaseno"] > 0

    phased = [r for r in rows if has_phase(r)]
    filtered = [r for r in rows if not has_phase(r)]

    by_phase: Dict[int, List[Dict[str, Any]]] = {}
    for r in phased:
        by_phase.setdefault(int(r["phaseno"]), []).append(r)

    # Tasks the order genuinely states without a phase - a standing detachment,
    # a preliminary operation - get their own group at the head of the table.
    # Dropping them would lose real tasking; filing them under Phase 1 would
    # assert a phase the order never gave.
    if filtered:
        by_phase[UNPHASED_ID] = filtered

    phases: List[Dict[str, Any]] = []
    for idx, num in enumerate(sorted(by_phase)):
        prows = by_phase[num]
        starts = [r["startTime"] for r in prows if r["startTime"] and not r["isCtgcy"]]
        ends = [r["endTime"] for r in prows if r["endTime"] and not r["isCtgcy"]]
        label = labels.get(num, "")

        objectives: List[Dict[str, str]] = []
        seen: set = set()
        for r in prows:
            obj = r["objective"]
            if obj and obj.lower() not in seen:
                seen.add(obj.lower())
                objectives.append(
                    {
                        "id": f"obj-{num}-{len(objectives) + 1}",
                        "label": f"OBJ {len(objectives) + 1}",
                        "text": obj,
                    }
                )

        unphased = num == UNPHASED_ID
        if unphased:
            name = "Unphased"
            label = "Tasks the order states without a phase"
            color = UNPHASED_COLOR
        else:
            name = f"Phase {num}"
            # Keyed to the phase number, not the loop index, so Phase 1 keeps
            # its colour whether or not an unphased group sits above it.
            color = PHASE_PALETTE[(num - 1) % len(PHASE_PALETTE)]

        phases.append(
            {
                "id": f"phase-{num}" if not unphased else "phase-unphased",
                "name": name,
                "label": label or name,
                "taskType": _phase_verb(label, prows),
                "taskDesc": label,
                "fromTime": min(starts, key=_sort_key) if starts else "",
                "toTime": max(ends, key=_sort_key) if ends else "",
                "east": "",
                "north": "",
                "color": color,
                "objectives": objectives,
                "rows": prows,
                "isUnphased": unphased,
            }
        )

    all_starts = [p["fromTime"] for p in phases if p["fromTime"]]
    all_ends = [p["toTime"] for p in phases if p["toTime"]]

    # The mission statement outranks the widest task window; the task window is
    # the fallback when the order states no overall bound.
    window = resolve_overall_window(raw_text, anchor)
    overall_from = window["from"] or (min(all_starts, key=_sort_key) if all_starts else "")
    overall_to = window["to"] or (max(all_ends, key=_sort_key) if all_ends else "")

    return {
        "planName": plan_name or (f"{issuing_unit} OPORD" if issuing_unit else "OPORD"),
        "isCtgcy": False,
        "overallFrom": overall_from,
        "overallTo": overall_to,
        "phases": phases,
        # ---- additive context the UI can show but is free to ignore -------
        "anchorMonYr": anchor,
        "issuingUnit": issuing_unit,
        "mandates": mandates,
        "overallFromSource": window["fromSource"] or ("Earliest phase start" if all_starts else "Not stated in order"),
        "overallToSource": window["toSource"] or ("Latest phase deadline" if all_ends else "Not stated in order"),
        # Shown in the "Unphased" group, not dropped.  Counted so the UI can
        # say how much of the order carried no phase.
        "unphasedCount": len(filtered),
        "phaseRecoveredCount": sum(1 for r in rows if r.get("phaseRecovered")),
        "objectiveRecoveredCount": sum(1 for r in rows if r.get("objectiveRecovered")),
        "timing": timing_summary,
    }


# ---------------------------------------------------------------------------
# Schema 1 - MetaData, scraped from the order header
# ---------------------------------------------------------------------------
def build_meta_data(registry: Dict[str, Any], raw_text: str = "") -> Dict[str, Any]:
    head = "\n".join((raw_text or "").splitlines()[:60])

    def grab(pattern: str) -> str:
        m = re.search(pattern, head, re.I)
        return _clean(m.group(1)) if m else ""

    # The mission is a paragraph, not a labelled field, so it is read with the
    # section reader rather than a key/value pattern.
    mission = " ".join(read_section(raw_text, "MISSION").split())[:400]
    phase_nums = {
        rec.get("PhNumer")
        for rec in (registry.get("phase_info") or [])
        if isinstance(rec.get("PhNumer"), int) and rec.get("PhNumer") > 0
    }

    return {
        "UnitName": _clean(registry.get("issuing_unit_name")),
        "PlayerName": grab(r"\b(?:player|appointment|from)\s*[:\-]\s*(.+)"),
        "Own/En": grab(r"\b(own|en(?:emy)?)\s*(?:forces|troops)?\s*[:\-]") or "Own",
        "OpOrdNumber": grab(r"\b(?:op(?:eration)?\s*(?:order|ord)|opord|oo)\s*(?:no\.?|number)?\s*[:\-#]?\s*(\w[\w/\-]*)"),
        "OpOrdInfo": grab(r"\b(?:ref(?:erence)?s?|map)\s*[:\-]\s*(.+)"),
        "Mission": mission,
        "No of Phases": len(phase_nums),
        "PrelimOps": "Yes" if (registry.get("prelim_ops_info") or []) else "No",
    }


# ---------------------------------------------------------------------------
# The full serving payload
# ---------------------------------------------------------------------------
def build_payload(
    registry: Dict[str, Any],
    raw_text: str = "",
    plan_name: Optional[str] = None,
    pipeline: str = "unit_pipeline",
    elapsed_ms: int = 0,
) -> Dict[str, Any]:
    """
    Everything the UI needs from one run, in one object.

    The canonical task list is emitted under several keys because three
    generations of consumer read it under different names; they are the same
    list, not copies that can drift.
    """
    from .tables import build_db_tables

    task_sync = build_task_sync(registry, plan_name=plan_name, raw_text=raw_text)
    db_tables = build_db_tables(registry, task_sync, raw_text=raw_text)
    flat = list(registry.get("flat_tasks") or [])
    agents = registry.get("master_agent_rows") or {}
    audit = list(registry.get("sibling_audit_trail") or [])

    agent_rows = [
        {
            "rowId": a.get("row_id"),
            "agentId": aid,
            "agentName": a.get("agent_name"),
            "agentType": a.get("agent_type"),
            "assignedUnit": a.get("assigned_unit"),
            "echelon": a.get("echelon"),
            "status": a.get("status"),
            "jsonCount": len(a.get("extracted_json") or []),
            "peerInteractions": a.get("peer_interactions") or [],
            "dynamicEdits": a.get("dynamic_edits") or [],
            "canPassInfoTo": a.get("can_pass_info_to") or [],
            "canReceiveInfoFrom": a.get("can_receive_info_from") or [],
        }
        for aid, a in agents.items()
    ]

    committed = [e for e in audit if e.get("verification_status") == "APPROVED_AND_COMMITTED"]
    rejected = [e for e in audit if e.get("verification_status") == "REJECTED"]

    return {
        "status": "SUCCESS",
        "pipeline": pipeline,
        "elapsed_ms": elapsed_ms,
        # --- the UI's primary contract ------------------------------------
        "task_sync": task_sync,
        # --- the same canonical list under the names older consumers use ---
        "tasks": flat,
        "commands": flat,
        "records": flat,
        "orders": flat,
        "flat_tasks": flat,
        "phases": task_sync["phases"],
        # --- the five schemas ---------------------------------------------
        "meta_data": build_meta_data(registry, raw_text),
        "prelim_ops_info": registry.get("prelim_ops_info") or [],
        "phase_info": registry.get("phase_info") or [],
        "audit_trail": audit,
        # --- the UI's other nine tabs, in its own row shape ----------------
        "db_tables": db_tables,
        "table_counts": {name: len(rows) for name, rows in db_tables.items()},
        # --- what makes the output arguable rather than merely plausible ---
        "provenance": {
            "issuingUnit": _clean(registry.get("issuing_unit_name")),
            "agents": agent_rows,
            "topology": registry.get("communication_topology") or {},
            "units": registry.get("units") or {},
            "totals": {
                "agents": registry.get("total_agents") or len(agent_rows),
                "units": registry.get("total_units") or 0,
                "tasks": len(flat),
                "phases": len(task_sync["phases"]),
                "peerChangesCommitted": len(committed),
                "peerChangesRejected": len(rejected),
                "unphasedShown": task_sync["unphasedCount"],
                "phasesRecovered": task_sync["phaseRecoveredCount"],
                "gatedRows": sum(1 for a in agent_rows if "SKIPPED" in str(a.get("status", ""))),
            },
        },
        # --- what the client-side extractor looks for, so the fallback path
        #     benefits from the same numbers --------------------------------
        "timing_summary": {
            "overall_from": task_sync["overallFrom"],
            "overall_to": task_sync["overallTo"],
            "anchor_mon_yr": task_sync["anchorMonYr"],
        },
        "metadata": {
            "operation_name": task_sync["planName"],
            "issuing_unit": task_sync["issuingUnit"],
        },
        # --- the untouched registry, for anyone who wants the raw thing ----
        "extracted": registry,
    }
