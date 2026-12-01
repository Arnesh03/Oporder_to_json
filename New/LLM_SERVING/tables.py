"""
LLM_SERVING.tables
------------------
The other nine tables of the operational database.

The pipeline's agents produce the tasking table and the two staff schemas.  The
UI, however, has ten tabs - Grouping, UnitData, Area Defining, SitInfo,
OwnSitInfo, Comd&Electr and MetaData besides - and every one of them was empty,
because nothing ever filled them.

They are filled here, deterministically, from text the slicer has already
separated: each unit's *grouping* block (held apart from its tasks precisely so
an attachment cannot be read as a task), the SITUATION paragraphs, and the
command section.  No model is called.  A field the order does not state is left
empty rather than guessed, and each row records the line it came from.

Column names match ``DB_TABLE_SCHEMAS`` in the UI's TaskSyncTable exactly; a
mismatch here shows up as a blank column there.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from .task_sync import (
    PHASE_HEADING_RE,
    _clean,
    _sort_key,
    parse_dtg,
    read_section,
)

NUMBER_WORDS: Dict[str, str] = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}

#: Task verb -> the kind of area the task's objective names.
AREA_TYPE_BY_VERB: List[tuple] = [
    (r"roadblock|block", "Roadblock"),
    (r"demolish|demolition|breach|destroy", "Demolition"),
    (r"infiltrat", "Rendezvous"),
    (r"firebase|firm\s*base", "Firebase"),
    (r"bridgehead|foothold|establish", "Bridgehead"),
    (r"reserve", "Reserve area"),
    (r"induct", "Induction route"),
    (r"captur|seiz|attack|assault|isolate|invest", "Objective"),
]


def _row(fields: List[str], values: Dict[str, Any], row_id: str) -> Dict[str, Any]:
    """A UI table row: every declared column present, missing ones empty."""
    return {
        "id": row_id,
        "values": {f: ("" if values.get(f) is None else str(values.get(f, ""))) for f in fields},
    }


def _qty(text: str) -> str:
    """A quantity written as a digit or a word: "two x ATGM detachments" -> 2."""
    m = re.search(r"\b(\d+)\s*(?:x|×)\b", text, re.I)
    if m:
        return m.group(1)
    m = re.search(rf"\b({'|'.join(NUMBER_WORDS)})\s*(?:x|×)\b", text, re.I)
    if m:
        return NUMBER_WORDS[m.group(1).lower()]
    return ""


def _duration(text: str) -> str:
    """A stated duration: "for Phase 1 only", "for entire duration of operations"."""
    m = re.search(
        r"\bfor\s+((?:the\s+)?(?:entire\s+)?(?:duration[^.;,]*|phase\s*\d+[^.;,]*|"
        r"[a-z]+\s+(?:phases?|operations?)[^.;,]*))",
        text,
        re.I,
    )
    return _clean(m.group(1)) if m else ""


# ---------------------------------------------------------------------------
# Grouping - read from each unit's grouping block
# ---------------------------------------------------------------------------
GROUPING_FIELDS = [
    "UnitName", "Qty", "GroupedTo", "Phaseno", "Duration",
    "FromDTG", "ToDTG", "DTG", "Grouped Unit", "Remarks",
]


def build_grouping(registry: Dict[str, Any], anchor: str = "") -> List[Dict[str, Any]]:
    """
    Who is attached to whom, for how long.

    The slicer keeps each unit's grouping block apart from its tasks, so this
    reads attachments without any risk of turning one into a task relationship.
    """
    rows: List[Dict[str, Any]] = []
    units: Dict[str, Any] = registry.get("units") or {}

    for unit in units.values():
        if not isinstance(unit, dict):
            continue
        owner = _clean(unit.get("unit_name"))
        text = unit.get("grouping_text") or ""
        current_phase: Optional[int] = None

        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue

            heading = PHASE_HEADING_RE.match(line)
            body = line
            if heading:
                current_phase = int(heading.group(1))
                body = line[heading.end():].strip(" .\t")
                if not body:
                    continue

            # "Orders later." / "Artillery grouping ... will be discussed
            # separately." state that there is no grouping yet.  The test is
            # whether deferral is the whole line: "Artillery FOO from medium
            # regiment (to be discussed)" still attaches an FOO, and recording
            # it as a bare remark would lose the attachment.
            stripped = re.sub(r"\s*\([^)]*\)\s*", " ", body).strip(" .")
            if re.fullmatch(
                r"(?:orders?\s+later|.{0,60}?(?:will\s+be\s+)?discussed\s+separately.{0,20})",
                stripped,
                re.I,
            ):
                rows.append(
                    _row(
                        GROUPING_FIELDS,
                        {"UnitName": owner, "Phaseno": current_phase or "", "Remarks": body.rstrip(".")},
                        f"grouping-{len(rows) + 1}",
                    )
                )
                continue

            attached_from = owner
            grouped_to = owner
            remainder = body

            # "Antitank Platoon.   Detach two x ATGM detachments to Commando
            # Platoon for entire duration" - the sub-unit doing the detaching
            # leads the line, and the receiving unit follows "to".
            lead = re.match(r"^([A-Z][A-Za-z&/\- ]{2,40}?)\.\s{1,}(?=[A-Z])", body)
            if lead:
                attached_from = _clean(lead.group(1))
                remainder = body[lead.end():].strip()

            detach = re.search(
                r"\bdetach(?:ed|ing)?\s+(.*?)\s+to\s+([A-Za-z0-9&/\- ]+?)"
                r"(?:\s+for\b|\s+as\s+ordered\b|\s+as\s+required\b|[.,;]|$)",
                remainder,
                re.I,
            )
            if detach:
                grouped_unit = _clean(detach.group(1))
                grouped_to = _clean(detach.group(2))
            else:
                grouped_unit = _clean(re.sub(r"\s*\([^)]*\)\s*", " ", remainder)).rstrip(".")

            note = ""
            paren = re.search(r"\(([^)]*)\)", remainder)
            if paren and not re.fullmatch(r"[A-Z]{2,6}", paren.group(1).strip()):
                # A parenthetical that expands an acronym - "(FOO)", "(BFSR)" -
                # is part of the name; anything longer is a note about it.
                note = _clean(paren.group(1))

            duration = _duration(remainder)
            if duration:
                # The duration is a property of the attachment, not part of the
                # attached unit's name.
                grouped_unit = _clean(
                    re.sub(rf"\bfor\s+{re.escape(duration)}\b", " ", grouped_unit, flags=re.I)
                ).rstrip(" .,")
            phase_in_text = re.search(r"\bphase\s*(\d+)\s*only\b", remainder, re.I)
            phase_value = current_phase
            if phase_in_text:
                phase_value = int(phase_in_text.group(1))

            rows.append(
                _row(
                    GROUPING_FIELDS,
                    {
                        "UnitName": attached_from,
                        "Qty": _qty(remainder),
                        "GroupedTo": grouped_to,
                        "Phaseno": phase_value or "",
                        "Duration": duration,
                        "Grouped Unit": grouped_unit,
                        "Remarks": note,
                    },
                    f"grouping-{len(rows) + 1}",
                )
            )

    return rows


# ---------------------------------------------------------------------------
# UnitData - where each unit is, by phase
# ---------------------------------------------------------------------------
UNIT_DATA_FIELDS = ["UnitName", "Phaseno", "Location/Polygon", "RelatedTask", "DTG", "Remarks"]


def build_unit_data(task_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per tasked unit per phase, with the place the task names."""
    rows: List[Dict[str, Any]] = []
    for row in task_rows:
        location = _clean(row.get("objective")) or _clean(row.get("startLoc"))
        dtg = _clean(row.get("endTime")) or _clean(row.get("startTime")) or _clean(row.get("dtgRaw"))
        remarks: List[str] = []
        if row.get("isCtgcy"):
            remarks.append("Contingency - on order")
        if row.get("grounded") is False:
            remarks.append("Not grounded in the unit's task text")
        if row.get("syncedFrom", "").startswith(("Sibling", "Phase")):
            remarks.append(row["syncedFrom"])

        rows.append(
            _row(
                UNIT_DATA_FIELDS,
                {
                    "UnitName": row.get("asltUnit"),
                    "Phaseno": row.get("phaseno") or "",
                    "Location/Polygon": location,
                    "RelatedTask": _clean(row.get("task")),
                    "DTG": dtg,
                    "Remarks": " · ".join(remarks),
                },
                f"unitdata-{len(rows) + 1}",
            )
        )
    return rows


# ---------------------------------------------------------------------------
# Area Defining - the places the order names, and what happens at them
# ---------------------------------------------------------------------------
AREA_FIELDS = ["AreaType", "Phaseno", "Location/Polygon", "RelatedTask", "DTG", "Remarks"]


def _area_type(verb: str) -> str:
    low = (verb or "").lower()
    for pattern, label in AREA_TYPE_BY_VERB:
        if re.search(pattern, low):
            return label
    return "Area"


FORCE_NOUN = re.compile(
    r"\b(?:enem(?:y|ies)|hostile|armour|armor|armoured|armored|mechani[sz]ed|"
    r"infantry|artiller(?:y|ies)|troops?|forces?|elements?|detachments?|"
    r"counter[\s-]?attack(?:ing|s)?|reinforcements?|"
    r"battalions?|brigades?|compan(?:y|ies)|platoons?|regiments?|divisions?|"
    r"sections?|squads?|columns?|bn|coy|pl)\b",
    re.I,
)


def _names_a_force(objective: str) -> bool:
    """
    True when an objective names a body of troops rather than a place.

    "Be prepared to engage oncoming enemy armour and any counterattack force"
    has a perfectly good objective - but it is a force, not ground.  Area
    Defining describes terrain, so putting that text in it draws an enemy
    formation on the overlay as though it were a named area.
    """
    return bool(objective) and bool(FORCE_NOUN.search(objective))


DAY_HHMM_CANON = re.compile(r"\b(\d{2})([0-2]\d[0-5]\d)\b")
HHMM_THEN_DAY = re.compile(
    r"\b([0-2]?\d[0-5]\d)\s*(?:hrs?|hours?|z)?\b[^0-9]{0,12}?\b(\d{1,2})\b"
)


def _when(dtg: str) -> Optional[Tuple[str, str]]:
    """
    ``(day, hhmm)`` from either DTG spelling the two sections use, else None.

    Preliminary Operations writes "2330 hrs 10 Feb 25"; the unit's own task line
    resolves to "102330 FEB 25".  Both name one moment, so an area row has to be
    able to tell that they do.
    """
    text = _clean(dtg)
    if not text:
        return None
    m = DAY_HHMM_CANON.search(text)
    if m:
        return m.group(1), m.group(2)
    m = HHMM_THEN_DAY.search(text)
    if m:
        return m.group(2).zfill(2), m.group(1).zfill(4)
    return None


def build_area_defining(task_rows: List[Dict[str, Any]], prelim_ops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Every named place, classified by what the order does there.

    One row per place per phase: the same objective captured in two phases is
    two rows, because the timing differs.
    """
    rows: List[Dict[str, Any]] = []
    seen: set = set()
    placed: Dict[Any, Dict[str, Any]] = {}

    def add(area_type: str, phase: Any, location: str, task: str, dtg: str, remarks: str) -> None:
        location = _clean(location)
        if not location:
            return
        key = (location.lower(), str(phase), _clean(task).lower())
        if key in seen:
            return

        # The order states a preliminary operation twice - once in EXECUTION ->
        # General, once in the unit's own task lines - and it may name the place
        # differently each time ("Area Flat", then "Flats").  That is one
        # roadblock, so one area: a row is also a duplicate when the same unit's
        # same task is already placed at the same moment.  Keyed on the moment,
        # not the phase, because two objectives can share a phase and must both
        # survive.
        moment = _when(dtg)
        task_key = (_clean(task).lower(), moment) if moment else None
        if task_key and task_key in placed:
            first = placed[task_key]
            if _clean(first["values"]["Location/Polygon"]).lower() != location.lower():
                note = 'Also written "%s" in the order.' % location
                existing = _clean(first["values"].get("Remarks"))
                if note not in existing:
                    first["values"]["Remarks"] = ("%s %s" % (existing, note)).strip()
            return

        seen.add(key)
        rows.append(
            _row(
                AREA_FIELDS,
                {
                    "AreaType": area_type,
                    "Phaseno": phase or "",
                    "Location/Polygon": location,
                    "RelatedTask": task,
                    "DTG": dtg,
                    "Remarks": remarks,
                },
                f"area-{len(rows) + 1}",
            )
        )
        if task_key:
            placed[task_key] = rows[-1]

    for record in prelim_ops or []:
        place = ""
        remark = _clean(record.get("Remarks"))
        at = re.search(r"\bat\s+([A-Z][\w \-]*)", remark or _clean(record.get("PrelimOps")))
        if at:
            place = _clean(at.group(1))
        add(
            _area_type(_clean(record.get("Task"))),
            "",
            place,
            f"{_clean(record.get('Task'))} ({_clean(record.get('TaskedUnit'))})",
            _clean(record.get("DTG")),
            "Preliminary operation",
        )

    for row in task_rows:
        # A row that is not grounded in its unit's task text does not define a
        # place on the map; including it would put "operations" on the overlay
        # as though it were terrain.
        if row.get("grounded") is False:
            continue
        # An objective can be grounded in the order and still not be a place.
        # A task aimed at a formation ("engage oncoming enemy armour and any
        # counterattack force") defines no terrain, so it gets no area row.
        if _names_a_force(_clean(row.get("objective"))):
            continue
        dtg = _clean(row.get("endTime")) or _clean(row.get("startTime"))
        note = row.get("syncedFrom", "") if str(row.get("syncedFrom", "")).startswith(("Sibling", "Phase")) else ""
        add(
            _area_type(_clean(row.get("task"))),
            row.get("phaseno") or "",
            _clean(row.get("objective")),
            f"{_clean(row.get('task'))} ({_clean(row.get('asltUnit'))})",
            dtg,
            note,
        )
        if _clean(row.get("startLoc")):
            add("Start location", row.get("phaseno") or "", _clean(row.get("startLoc")),
                f"{_clean(row.get('task'))} ({_clean(row.get('asltUnit'))})", dtg, "")

    return rows


# ---------------------------------------------------------------------------
# SitInfo / OwnSitInfo - the SITUATION paragraphs
# ---------------------------------------------------------------------------
SIT_FIELDS = ["UnitName", "Ensit", "Own Sit"]
OWN_SIT_FIELDS = ["UnitName", "OwnSit", "SubUnit", "Task"]

# "52 Infantry Brigade will establish passage south of canal, ..."
# A parenthetical may sit between the formation and its verb - "11 Infantry
# Divisions (with mechanized battalion ex 223 Armoured Regiment under command)
# will establish foothold..." - so allow one before the verb.
FORMATION_TASK_RE = re.compile(
    r"\b((?:\d+\s+)?[A-Z][A-Za-z]*(?:\s+(?:Infantry|Armoured|Armored|Mechanized|Mechanised|Engineer|Artillery|Corps|Division|Divisions|Brigade|Battalion|Regiment|Company|Platoon))+)"
    r"\s*(?:\([^)]*\)\s*)?"
    r"(?:will|is to|are to|shall)\s+([^.;]+)",
)


def build_sit_info(raw_text: str, issuing_unit: str) -> List[Dict[str, Any]]:
    """The enemy and own pictures, as the order states them."""
    enemy = " ".join(read_section(raw_text, "Enemy").split())
    own = " ".join(read_section(raw_text, "Own").split())
    if not enemy and not own:
        return []
    return [_row(SIT_FIELDS, {"UnitName": issuing_unit, "Ensit": enemy, "Own Sit": own}, "sitinfo-1")]


def build_own_sit_info(raw_text: str, issuing_unit: str) -> List[Dict[str, Any]]:
    """
    The friendly formations named in the Own paragraph, and what each is doing.

    These are the flanking and higher formations the battalion's own plan hangs
    off; they are not subordinate units, so the agents never extract them.
    """
    own = read_section(raw_text, "Own")
    if not own:
        return []

    rows: List[Dict[str, Any]] = []
    seen: set = set()
    for match in FORMATION_TASK_RE.finditer(" ".join(own.split())):
        unit = _clean(match.group(1))
        task = _clean(match.group(2))
        key = (unit.lower(), task.lower()[:40])
        if key in seen or not task:
            continue
        seen.add(key)
        rows.append(
            _row(
                OWN_SIT_FIELDS,
                {
                    "UnitName": issuing_unit,
                    "OwnSit": unit,
                    "SubUnit": unit,
                    "Task": task,
                },
                f"ownsit-{len(rows) + 1}",
            )
        )
    return rows


# ---------------------------------------------------------------------------
# Command & Electronics
# ---------------------------------------------------------------------------
COMD_FIELDS = ["HQName", "PhNum", "Loc", "Remarks"]


def build_comd_electr(raw_text: str, issuing_unit: str) -> List[Dict[str, Any]]:
    """
    Headquarters locations and signal arrangements.

    Many orders carry this section as a description of what it will contain
    rather than populated detail; in that case the lines are recorded as
    remarks instead of being silently dropped.
    """
    section = read_section(raw_text, "COMMAND AND ELECTRONICS") or read_section(
        raw_text, "COMMAND AND SIGNAL"
    )
    if not section:
        return []

    rows: List[Dict[str, Any]] = []
    for raw in section.splitlines():
        line = raw.strip()
        if not line:
            continue
        phase = ""
        heading = PHASE_HEADING_RE.match(line)
        if heading:
            phase = heading.group(1)
            line = line[heading.end():].strip(" .")
        # Only a stated position counts as a location.  This section is often
        # a description of what it will contain ("Location of HQ in different
        # phases of the operations"), and reading that as an HQ sited at
        # "of HQ in different phases" would be worse than leaving it blank.
        loc = ""
        at = re.search(r"\b(?:at|located\s+at)\s+((?:grid\s+)?[A-Z0-9][\w \-]*)", line, re.I)
        if at:
            loc = _clean(at.group(1))
        hq = ""
        hq_m = re.search(r"\b((?:[A-Z][\w]*\s+){0,3}HQ(?:\s+[A-Z][\w]*){0,3})\b", line)
        if hq_m and loc:
            hq = _clean(hq_m.group(1))
        rows.append(
            _row(
                COMD_FIELDS,
                {"HQName": hq or (issuing_unit if loc else ""), "PhNum": phase, "Loc": loc, "Remarks": line},
                f"comd-{len(rows) + 1}",
            )
        )
    return rows


# ---------------------------------------------------------------------------
# The whole set
# ---------------------------------------------------------------------------
PRELIM_FIELDS = ["UnitName", "PrelimOps", "Task", "TaskedUnit", "DTG", "Remarks"]
PHASE_FIELDS = ["UnitName", "PhNumer", "Task"]


def build_db_tables(
    registry: Dict[str, Any],
    task_sync: Dict[str, Any],
    raw_text: str = "",
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Every UI table, keyed by the tab id the TaskSyncTable uses.

    Returns rows in the UI's own ``{id, values}`` shape so the table renders
    them without a translation step on the client.
    """
    issuing_unit = _clean(registry.get("issuing_unit_name"))
    anchor = task_sync.get("anchorMonYr", "")

    # Every task row, phased and unphased alike.
    task_rows: List[Dict[str, Any]] = []
    for phase in task_sync.get("phases", []):
        task_rows.extend(phase.get("rows", []))

    prelim = [
        _row(PRELIM_FIELDS, record, f"prelim-{i + 1}")
        for i, record in enumerate(registry.get("prelim_ops_info") or [])
    ]
    phase_info = [
        _row(PHASE_FIELDS, record, f"phase-{i + 1}")
        for i, record in enumerate(registry.get("phase_info") or [])
    ]

    return {
        "prelimOps": prelim,
        "phaseInfo": phase_info,
        "grouping": build_grouping(registry, anchor),
        "areaDefining": build_area_defining(task_rows, registry.get("prelim_ops_info") or []),
        "unitData": build_unit_data(task_rows),
        "sitInfo": build_sit_info(raw_text, issuing_unit),
        "ownSitInfo": build_own_sit_info(raw_text, issuing_unit),
        "comdElectr": build_comd_electr(raw_text, issuing_unit),
    }
