"""
LLM_Parsing.unit_pipeline.unit_slicer
-------------------------------------
Deterministic unit text slicer. Extracts exact raw text blocks, grouping information,
phase-by-phase task paragraphs for each discovered unit, as well as EXECUTION -> General
and Coordination Instructions.
"""

from __future__ import annotations
import re
from dataclasses import dataclass
from typing import List, Dict, Optional, Tuple
from .unit_finder import DiscoveredUnit, UnitFinder, normalize_unit_name


@dataclass
class SlicedUnitText:
    unit_id: str
    unit_name: str
    raw_name: str
    echelon: str
    full_text: str
    grouping_text: str = ""
    tasks_text: str = ""
    subsequent_text: str = ""
    raw_lines: List[str] = None


class UnitSlicer:
    """Slices the OPORD document into isolated, per-unit and general text blocks."""

    MAJOR_SECTION_BOUNDARIES = [
        r"^Coordination\s+Instructions\b",
        r"^ADMINISTRATION\s+AND\s+LOGISTICS\b",
        r"^COMMAND\s+AND\s+ELECTRONICS\b",
        r"^COMMAND\s+AND\s+SIGNAL\b",
        r"^ANNEX\b",
        r"^APPENDIX\b",
    ]

    DEFERRAL_PATTERNS = [
        r"(?:grouping\s+and\s+tasks|orders|format)\s+will\s+be\s+discussed\s+separately",
        r"will\s+take\s+a\s+different\s+format",
        r"\borders\s+later\b",
        r"\b(?:nil|not\s+applicable|none)\b",
    ]

    TACTICAL_ACTION_VERBS = [
        r"\b(?:Capture|Infiltrate|Induct|Isolate|Invest|Demolish|Establish|Support|Detach|Deploy|Secure|Seize|Engage|Provide\s+firebase|Provide\s+firm\s+base|Act\s+as\s+reserve)\b"
    ]

    @classmethod
    def extract_issuing_unit(cls, text: str) -> str:
        """Extracts the top-level issuing unit from the document title/header."""
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        for line in lines[:10]:
            # e.g., "12 Infantry Battalion Orders", "HEADQUARTERS 7 INFANTRY DIVISION"
            m = re.search(r"(\d+\s+(?:Infantry|Armoured|Mechanised)\s+(?:Battalion|Brigade|Division))", line, re.IGNORECASE)
            if m:
                return normalize_unit_name(m.group(1))
            m2 = re.search(r"(?:Headquarters|HQ)\s+(\d+\s+[A-Za-z\s]+?(?:Division|Brigade|Battalion))", line, re.IGNORECASE)
            if m2:
                return normalize_unit_name(m2.group(1))
        return "Command HQ"

    @classmethod
    def slice_general_section(cls, text: str, units: List[DiscoveredUnit]) -> str:
        """
        Slices the 'EXECUTION -> General' block from EXECUTION until the first subordinate unit.
        """
        lines = text.splitlines()
        exec_start = -1
        for i, line in enumerate(lines):
            if re.match(r"^EXECUTION\b", line.strip(), re.IGNORECASE):
                exec_start = i
                break

        if exec_start == -1:
            return ""

        # First unit line index
        first_unit_idx = len(lines)
        if units and units[0].header_line_index > exec_start:
            first_unit_idx = units[0].header_line_index

        general_lines = lines[exec_start:first_unit_idx]
        return "\n".join(general_lines).strip()

    @classmethod
    def slice_coordination_section(cls, text: str) -> str:
        """Slices the Coordination Instructions block."""
        lines = text.splitlines()
        coord_start = -1
        for i, line in enumerate(lines):
            if re.match(r"^Coordination\s+Instructions\b", line.strip(), re.IGNORECASE):
                coord_start = i
                break

        if coord_start == -1:
            return ""

        coord_end = len(lines)
        for i in range(coord_start + 1, len(lines)):
            l_strip = lines[i].strip()
            if any(re.match(b_pat, l_strip, re.IGNORECASE) for b_pat in cls.MAJOR_SECTION_BOUNDARIES if not re.match(r"^Coordination", b_pat)):
                coord_end = i
                break

        return "\n".join(lines[coord_start:coord_end]).strip()

    @classmethod
    def is_deferred_or_empty_unit(cls, sliced: SlicedUnitText) -> Tuple[bool, str]:
        """
        Pre-flight harness check to detect if a unit has no operational tasks or is deferred.
        Returns (is_deferred: bool, reason: str).
        """
        raw = sliced.full_text.strip()
        tasks = sliced.tasks_text.strip()

        # If tasks_text has explicit tactical action verbs, it is NOT deferred
        has_task_verbs = False
        if tasks:
            for v_pat in cls.TACTICAL_ACTION_VERBS:
                if re.search(v_pat, tasks, re.IGNORECASE):
                    has_task_verbs = True
                    break

        if has_task_verbs:
            return False, "Actionable tasks present in tasks slice"

        # With no tasks slice, fall back to the unit's other text - but never to
        # its grouping block.  Grouping records what a unit is given or lends
        # out ("Antitank Platoon. Detach two x ATGM detachments to Commando
        # Platoon"), and those verbs describe an attachment, not a task.  The
        # slicer holds grouping apart from tasks precisely to stop that text
        # becoming tasking; scanning full_text here put it straight back, so a
        # unit whose only text was grouping passed the sieve and its agent
        # invented tasks out of the attachment list.
        grouping = (sliced.grouping_text or "").strip()

        # Drop the unit's own header line and its name before scanning.  Several
        # unit names contain a word that is also a tactical verb - "Support
        # Company" carries "Support", "Commando Platoon" nearly carries one - so
        # leaving the header in means a unit can be judged actionable purely on
        # the strength of what it is called.
        body_lines = raw.splitlines()
        outside_grouping = "\n".join(body_lines[1:]) if len(body_lines) > 1 else ""
        for name in (sliced.unit_name, sliced.raw_name):
            if name and name.strip():
                outside_grouping = re.sub(
                    re.escape(name.strip()), " ", outside_grouping, flags=re.IGNORECASE
                )

        if grouping:
            outside_grouping = outside_grouping.replace(grouping, " ")
            # grouping_text can be re-joined differently from full_text, so drop
            # its lines individually as well rather than trusting one replace.
            for g_line in grouping.splitlines():
                g_line = g_line.strip()
                if g_line:
                    outside_grouping = outside_grouping.replace(g_line, " ")

        has_raw_verbs = False
        for v_pat in cls.TACTICAL_ACTION_VERBS:
            if re.search(v_pat, outside_grouping, re.IGNORECASE):
                has_raw_verbs = True
                break

        grouping_only_verbs = False
        if not has_raw_verbs and grouping:
            for v_pat in cls.TACTICAL_ACTION_VERBS:
                if re.search(v_pat, grouping, re.IGNORECASE):
                    grouping_only_verbs = True
                    break

        # Check if unit text only contains deferral phrases (e.g. Artillery)
        for p in cls.DEFERRAL_PATTERNS:
            if re.search(p, tasks or raw, re.IGNORECASE):
                if not has_task_verbs:
                    return True, "Tasks deferred to separate discussion/format"

        if not tasks and not has_raw_verbs:
            if grouping_only_verbs:
                return True, "No task lines: the unit's only tactical text is its grouping block"
            return True, "No actionable tactical tasks or phase paragraphs present"

        return False, "Actionable tasks present"

    @classmethod
    def slice_document(cls, text: str, units: List[DiscoveredUnit]) -> Dict[str, SlicedUnitText]:
        """
        Takes the document text and the list of discovered units, and slices out
        the exact text segment belonging to each unit.
        """
        lines = text.splitlines()
        sliced_map: Dict[str, SlicedUnitText] = {}

        if not units:
            return sliced_map

        for i, unit in enumerate(units):
            start_line_idx = unit.header_line_index
            if start_line_idx < 0 or start_line_idx >= len(lines):
                continue

            if i + 1 < len(units):
                end_line_idx = units[i + 1].header_line_index
            else:
                end_line_idx = len(lines)

            # Check if there is a major section boundary before end_line_idx
            for scan_idx in range(start_line_idx + 1, end_line_idx):
                line_str = lines[scan_idx].strip()
                is_boundary = False
                for b_pat in cls.MAJOR_SECTION_BOUNDARIES:
                    if re.match(b_pat, line_str, re.IGNORECASE):
                        is_boundary = True
                        break
                if is_boundary:
                    end_line_idx = scan_idx
                    break

            unit_lines = lines[start_line_idx:end_line_idx]
            unit_block_text = "\n".join(unit_lines).strip()

            # Separate grouping, tasks, and subsequent
            grouping_text, tasks_text, subsequent_text = cls._parse_unit_internal_sections(unit_lines)

            sliced_map[unit.unit_id] = SlicedUnitText(
                unit_id=unit.unit_id,
                unit_name=unit.normalized_name,
                raw_name=unit.raw_name,
                echelon=unit.echelon,
                full_text=unit_block_text,
                grouping_text=grouping_text,
                tasks_text=tasks_text,
                subsequent_text=subsequent_text,
                raw_lines=unit_lines,
            )

        return sliced_map

    @classmethod
    def _parse_unit_internal_sections(cls, unit_lines: List[str]) -> tuple[str, str, str]:
        """Parses internal sections (Grouping, Tasks, Subsequent Operations) inside a unit block."""
        grouping_lines: List[str] = []
        tasks_lines: List[str] = []
        subsequent_lines: List[str] = []

        current_mode = "header"

        for line in unit_lines[1:]:  # Skip unit title line
            l_strip = line.strip()
            if not l_strip:
                continue

            if re.match(r"^Grouping\b[\s\:\-\.]*", l_strip, re.IGNORECASE):
                current_mode = "grouping"
                inline_content = re.sub(r"^Grouping\b[\s\:\-\.]*", "", l_strip).strip()
                if inline_content:
                    grouping_lines.append(inline_content)
                continue

            if re.match(r"^(Tasks|Task)\b[\s\:\-\.]*", l_strip, re.IGNORECASE):
                current_mode = "tasks"
                inline_content = re.sub(r"^(Tasks|Task)\b[\s\:\-\.]*", "", l_strip).strip()
                if inline_content:
                    tasks_lines.append(inline_content)
                continue

            if re.match(r"^Subsequent\s+Operations\b[\s\:\-\.]*", l_strip, re.IGNORECASE):
                current_mode = "subsequent"
                inline_content = re.sub(r"^Subsequent\s+Operations\b[\s\:\-\.]*", "", l_strip).strip()
                if inline_content:
                    subsequent_lines.append(inline_content)
                continue

            # Append to current section
            if current_mode == "grouping":
                grouping_lines.append(l_strip)
            elif current_mode == "tasks":
                tasks_lines.append(l_strip)
            elif current_mode == "subsequent":
                subsequent_lines.append(l_strip)
            else:
                grouping_lines.append(l_strip)

        return (
            "\n".join(grouping_lines).strip(),
            "\n".join(tasks_lines).strip(),
            "\n".join(subsequent_lines).strip(),
        )
