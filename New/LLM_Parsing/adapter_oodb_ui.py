"""
LLM_Parsing.adapter_oodb_ui
----------------------------
Bidirectional adapter bridging Parth's 9-stage OODB v2 extraction pipeline
(oodb_schema_v2.0.json) and Single-Command Extraction with the hierarchical
battalion OPORD schema (bn_opord_schema_v1.json) and Wargaming UI.

Zero modifications to Parth's pipeline code or UI frontend required.
"""

from __future__ import annotations
import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

REPO_ROOT = Path(__file__).resolve().parent.parent

# Task Code Dictionary (from schema/codebooks/task_codes.json & military doctrine)
TASK_CODE_TO_VERB = {
    1: "In reserve",
    2: "Capture",
    3: "Establish",
    4: "Isolate",
    5: "Breach",
    6: "Defend",
    7: "Attack",
    8: "Support",
    9: "Move",
    10: "Invest",
    11: "Secure",
    12: "Hold",
}

# Purpose Code Dictionary (from schema/codebooks/related_to_purpose_codes.json)
PURPOSE_CODE_TO_DESC = {
    1: "Attack",
    2: "In reserve",
    3: "Provide Firebase",
    4: "Screening",
    5: "Flank Protection",
}


def _clean_id(name: str) -> str:
    """Creates a clean identifier string from a name (e.g. '12 INF BN' -> '12_INF_BN')."""
    if not name:
        return "UNKNOWN"
    s = re.sub(r"[^A-Za-z0-9]+", "_", str(name).strip())
    return s.strip("_") or "UNKNOWN"


def _infer_echelon(name: str) -> str:
    """Infers military echelon from unit name."""
    lower = str(name).lower()
    if "div" in lower or "division" in lower:
        return "DIV"
    if "bde" in lower or "brigade" in lower:
        return "BDE"
    if "bn" in lower or "battalion" in lower or "regt" in lower or "regiment" in lower:
        return "BN"
    if "coy" in lower or "company" in lower or "sqn" in lower or "squadron" in lower:
        return "COY"
    if "pl" in lower or "platoon" in lower or "troop" in lower:
        return "PL"
    return "BN"


def _infer_unit_type(name: str) -> str:
    """Infers unit type name."""
    lower = str(name).lower()
    if "armd" in lower or "armour" in lower or "tank" in lower:
        return "ArmouredBattalion" if "bn" in lower else "ArmouredBrigade"
    if "arty" in lower or "artillery" in lower:
        return "ArtilleryBrigade"
    if "mech" in lower:
        return "MechanisedBattalion"
    if "coy" in lower or "company" in lower:
        return "InfantryCompany"
    return "InfantryBattalion"


def _format_task_verb(task_val: Any) -> str:
    """Converts task int code or string to canonical human-readable verb."""
    if task_val is None:
        return "Capture"
    if isinstance(task_val, int):
        return TASK_CODE_TO_VERB.get(task_val, f"Task_{task_val}")
    if isinstance(task_val, str) and task_val.isdigit():
        return TASK_CODE_TO_VERB.get(int(task_val), f"Task_{task_val}")
    s = str(task_val).strip()
    return s if s else "Capture"


def _format_purpose(purpose_val: Any) -> str:
    """Converts purpose int code or string to readable purpose string."""
    if purpose_val is None:
        return ""
    if isinstance(purpose_val, int):
        return PURPOSE_CODE_TO_DESC.get(purpose_val, f"Purpose_{purpose_val}")
    if isinstance(purpose_val, str) and purpose_val.isdigit():
        return PURPOSE_CODE_TO_DESC.get(int(purpose_val), f"Purpose_{purpose_val}")
    return str(purpose_val).strip()


def oodb_v2_to_ui_schema(
    record: Dict[str, Any],
    provenance: Optional[Dict[str, Any]] = None,
    errors: Optional[List[Any]] = None,
    raw_text: str = "",
) -> Dict[str, Any]:
    """
    Transforms Parth's 10-table OODB v2.0 record (oodb_schema_v2.0.json) into the
    hierarchical battalion OPORD document (bn_opord_schema_v1.json) expected by
    the Wargaming UI and Task Sync Matrix, while preserving all raw OODB tables.
    """
    meta = record.get("MetaData") or {}
    prelim_ops = record.get("PrelimOpsInfo") or []
    phase_info = record.get("Phase Info") or []
    tasking = record.get("Tasking") or []
    grouping = record.get("Grouping") or []
    areas = record.get("Area Defining") or []
    unit_data = record.get("UnitData") or []
    sit_info = record.get("SitInfo") or []
    own_sit_info = record.get("OwnSitInfo") or []
    comd_electr = record.get("Comd&Electr") or []

    # 1. Base Metadata
    issuing_hq = meta.get("UnitName") or "12 INF BN"
    opord_no = str(meta.get("OpOrdNumber") or "")
    op_name = meta.get("OpOrdInfo") or meta.get("PlayerName") or "Operation"
    mission_text = meta.get("Mission") or ""

    doc_id = _clean_id(op_name if op_name != "Operation" else issuing_hq)

    # 2. Extract Phase List
    phases: List[Dict[str, Any]] = []
    seen_phase_nums = set()

    # Collect from Phase Info
    for p_row in phase_info:
        p_num = p_row.get("PhNumer") or p_row.get("Phaseno")
        if p_num is not None:
            try:
                p_int = int(p_num)
                if p_int not in seen_phase_nums:
                    seen_phase_nums.add(p_int)
                    task_str = _format_task_verb(p_row.get("Task"))
                    phases.append({
                        "phase_id": f"PHASE_{p_int}",
                        "name": f"Phase {p_int}",
                        "sequence": p_int,
                        "time": {
                            "kind": "absolute",
                            "raw": "",
                            "start_iso": "",
                            "end_iso": "",
                            "reference": "",
                            "offset_minutes": None,
                        },
                        "purpose": task_str,
                    })
            except ValueError:
                pass

    # Collect any extra phases from Tasking
    for t_row in tasking:
        p_num = t_row.get("Phaseno")
        if p_num is not None:
            try:
                p_int = int(p_num)
                if p_int not in seen_phase_nums:
                    seen_phase_nums.add(p_int)
                    phases.append({
                        "phase_id": f"PHASE_{p_int}",
                        "name": f"Phase {p_int}",
                        "sequence": p_int,
                        "time": {
                            "kind": "absolute",
                            "raw": t_row.get("Timing") or t_row.get("DTG") or "",
                            "start_iso": "",
                            "end_iso": "",
                            "reference": "",
                            "offset_minutes": None,
                        },
                        "purpose": f"Phase {p_int} Execution",
                    })
            except ValueError:
                pass

    # Sort phases by sequence
    phases.sort(key=lambda x: x["sequence"])
    if not phases:
        phases = [
            {
                "phase_id": "PHASE_1",
                "name": "Phase 1",
                "sequence": 1,
                "time": {"kind": "absolute", "raw": "", "start_iso": "", "end_iso": "", "reference": "", "offset_minutes": None},
                "purpose": "Phase 1 Execution",
            }
        ]

    # 3. Extract Tasks & Objectives
    tasks: List[Dict[str, Any]] = []
    locations: List[Dict[str, Any]] = []
    objectives_cm: List[Dict[str, Any]] = []
    seen_loc_ids = set()
    seen_cm_ids = set()

    # Areas Defining -> locations & control measures
    for a_row in areas:
        area_name = a_row.get("AreaName") or a_row.get("Location/Polygon")
        area_type = str(a_row.get("AreaType") or "location")
        if area_name:
            loc_id = f"LOC_{_clean_id(area_name)}"
            if loc_id not in seen_loc_ids:
                seen_loc_ids.add(loc_id)
                grid_val = str(a_row.get("Location/Polygon") or f"{a_row.get('North','')}, {a_row.get('East','')}".strip(", "))
                locations.append({
                    "loc_id": loc_id,
                    "name": area_name,
                    "type": area_type.lower(),
                    "grid": grid_val,
                    "point": {"lat": None, "lon": None},
                    "geometry_wkt": "",
                })
            if "obj" in area_type.lower() or "objective" in area_name.lower():
                cm_id = f"OBJ_{_clean_id(area_name)}"
                if cm_id not in seen_cm_ids:
                    seen_cm_ids.add(cm_id)
                    objectives_cm.append({
                        "cm_id": cm_id,
                        "name": area_name,
                        "loc_id": loc_id,
                        "priority": len(objectives_cm) + 1,
                    })

    # Tasking rows -> Tasks
    for idx, t_row in enumerate(tasking):
        p_num = t_row.get("Phaseno") or 1
        p_id = f"PHASE_{p_num}"
        unit_name = t_row.get("UnitName") or f"Unit_{idx+1}"
        task_verb = _format_task_verb(t_row.get("Task"))
        obj_name = t_row.get("Objective") or ""
        timing_raw = t_row.get("Timing") or t_row.get("DTG") or ""
        related_to = t_row.get("RelatedTo") or ""
        rel_purpose = _format_purpose(t_row.get("RelatedToPuropse"))
        remarks = t_row.get("Remarks") or ""
        formation = t_row.get("Formation") or ""
        start_loc = t_row.get("StartLoc") or ""
        succ_signal = t_row.get("Success Signal") or ""

        obj_refs = []
        if obj_name:
            loc_id = f"LOC_{_clean_id(obj_name)}"
            cm_id = f"OBJ_{_clean_id(obj_name)}"
            if loc_id not in seen_loc_ids:
                seen_loc_ids.add(loc_id)
                locations.append({
                    "loc_id": loc_id,
                    "name": obj_name,
                    "type": "objective",
                    "grid": "",
                    "point": {"lat": None, "lon": None},
                    "geometry_wkt": "",
                })
            if cm_id not in seen_cm_ids:
                seen_cm_ids.add(cm_id)
                objectives_cm.append({
                    "cm_id": cm_id,
                    "name": obj_name,
                    "loc_id": loc_id,
                    "priority": len(objectives_cm) + 1,
                })
            obj_refs.append({
                "loc_id": loc_id,
                "cm_id": cm_id,
                "description": f"{task_verb} {obj_name}".strip(),
            })

        tasks.append({
            "task_id": f"T{idx+1}",
            "parent_id": "",
            "phase_id": p_id,
            "sequence": idx + 1,
            "unit": unit_name,
            "supported_unit": related_to,
            "related_to_purpose": rel_purpose,
            "task_verb": task_verb,
            "task_type": "main" if not related_to else "support",
            "is_main_effort": idx == 0,
            "objective_refs": obj_refs,
            "axis": "",
            "time": {
                "kind": "absolute",
                "raw": timing_raw,
                "start_iso": "",
                "end_iso": "",
                "reference": "",
                "offset_minutes": None,
            },
            "formation": formation,
            "start_loc": start_loc,
            "success_signal": succ_signal,
            "remarks": remarks,
        })

    # 4. Extract Grouping Units
    units_list: List[Dict[str, Any]] = []
    seen_units = set()

    # Add Issuing HQ
    issuing_id = _clean_id(issuing_hq)
    units_list.append({
        "unit_id": issuing_id,
        "name": issuing_hq,
        "echelon": _infer_echelon(issuing_hq),
        "unit_type": _infer_unit_type(issuing_hq),
        "parent_id": "",
        "specialisations": [],
        "is_attachment": False,
        "support_relationship": "",
        "command_relationship": "Organic",
        "effective_from_phase": "PHASE_1",
        "effective_to_phase": "",
    })
    seen_units.add(issuing_hq)

    # From Grouping & UnitData
    for g_row in grouping + unit_data:
        u_name = g_row.get("UnitName") or g_row.get("TaskedUnit")
        if u_name and u_name not in seen_units:
            seen_units.add(u_name)
            u_id = _clean_id(u_name)
            parent = g_row.get("UnderComd") or g_row.get("Grouping") or issuing_id
            units_list.append({
                "unit_id": u_id,
                "name": u_name,
                "echelon": _infer_echelon(u_name),
                "unit_type": _infer_unit_type(u_name),
                "parent_id": parent,
                "specialisations": [],
                "is_attachment": bool(g_row.get("Attachments")),
                "support_relationship": str(g_row.get("InSpOf") or ""),
                "command_relationship": "Under Command" if g_row.get("UnderComd") else "",
                "effective_from_phase": "PHASE_1",
                "effective_to_phase": "",
            })

    # Add units from tasking if not yet listed
    for t_row in tasking:
        u_name = t_row.get("UnitName")
        if u_name and u_name not in seen_units:
            seen_units.add(u_name)
            u_id = _clean_id(u_name)
            p_num = t_row.get("Phaseno") or 1
            units_list.append({
                "unit_id": u_id,
                "name": u_name,
                "echelon": _infer_echelon(u_name),
                "unit_type": _infer_unit_type(u_name),
                "parent_id": issuing_id,
                "specialisations": [],
                "is_attachment": False,
                "support_relationship": "",
                "command_relationship": "",
                "effective_from_phase": f"PHASE_{p_num}",
                "effective_to_phase": "",
            })

    # 5. Extract Situation Details
    higher_intent = ""
    friendly_text = ""
    for own in own_sit_info:
        if own.get("HigherHqIntention"):
            higher_intent = own["HigherHqIntention"]
        if own.get("Own Sit"):
            friendly_text = own["Own Sit"]
        elif own.get("Mission"):
            friendly_text = own["Mission"]

    enemy_text = ""
    enemy_coa = ""
    for sit in sit_info:
        if sit.get("EnemySit"):
            enemy_text = sit["EnemySit"]
        elif sit.get("Ensit"):
            enemy_text = sit["Ensit"]
        if sit.get("Remarks"):
            enemy_coa = sit["Remarks"]

    # 6. Extract Command & Signal Details
    hqs = []
    radio_silence = ""
    for cmd in comd_electr:
        hq_name = cmd.get("HQName") or cmd.get("UnitName") or f"{issuing_hq} HQ"
        hq_loc = cmd.get("Loc") or cmd.get("HqLoc") or ""
        if hq_name:
            hqs.append({"name": hq_name, "location": hq_loc})
        if cmd.get("RadioSilence"):
            radio_silence = cmd["RadioSilence"]

    # 7. Build Canonical 13-Field DRDO Records (for Single Command views)
    single_command_records: List[Dict[str, Any]] = []
    for idx, t_row in enumerate(tasking):
        single_command_records.append({
            "Phaseno": t_row.get("Phaseno") or 1,
            "UnitName": t_row.get("UnitName") or f"Unit_{idx+1}",
            "Task": _format_task_verb(t_row.get("Task")),
            "Related from": t_row.get("Related from") or issuing_hq,
            "Formation": t_row.get("Formation") or "Two-front formation",
            "Objective": t_row.get("Objective") or "",
            "RelatedTo": t_row.get("RelatedTo") or "-",
            "RelatedToPuropse": _format_purpose(t_row.get("RelatedToPuropse")),
            "StartLoc": t_row.get("StartLoc") or "FUP Alpha",
            "TimingType": "NLT" if "NLT" in str(t_row.get("Timing") or "") else "ST",
            "DTG": t_row.get("Timing") or t_row.get("DTG") or "",
            "Success Signal": t_row.get("Success Signal") or "Green star flare",
            "Remarks": t_row.get("Remarks") or "Maintain radio silence",
        })

    # 8. Assemble Full Hierarchical Schema
    opord_doc: Dict[str, Any] = {
        "schema_version": "bn_opord_schema_v1",
        "doc_id": doc_id,
        "classification": "UNCLASSIFIED",
        "echelon": _infer_echelon(issuing_hq),
        "doctrine_source": "OODB_v2_Pipeline",
        "metadata": {
            "issuing_hq": issuing_hq,
            "opord_number": opord_no,
            "operation_name": op_name,
            "issue_time_iso": "",
            "time_zone": "Z",
            "location": locations[0]["name"] if locations else "",
            "references": [],
        },
        "terrain": {
            "text": "",
            "diagrams": [],
        },
        "situation": {
            "higher_intent_text": higher_intent or mission_text,
            "higher_intent_unit": comd_electr[0].get("ComdHQ", "") if comd_electr else "",
            "enemy": {
                "text": enemy_text,
                "coa_summary": enemy_coa,
                "strength_estimate": "",
                "dispositions": enemy_text,
                "capabilities": "",
                "vulnerabilities": "",
            },
            "friendly": {
                "text": friendly_text or f"{issuing_hq} conducting operations.",
                "higher_scheme_of_maneuver": higher_intent,
                "adjacent_units": [],
            },
            "civil": {
                "text": "",
            },
            "assumptions": [],
            "constraints": [],
        },
        "mission": {
            "unit": issuing_hq,
            "task_verb": _format_task_verb(phase_info[0].get("Task") if phase_info else 2),
            "objectives": [mission_text] if mission_text else [o["name"] for o in objectives_cm[:2]],
            "time": {
                "kind": "absolute",
                "raw": tasking[0].get("Timing") or tasking[0].get("DTG") or "" if tasking else "",
                "start_iso": "",
                "end_iso": "",
                "reference": "",
                "offset_minutes": None,
            },
            "purpose": mission_text,
        },
        "phases": phases,
        "grouping": {
            "units": units_list,
            "relations": [],
        },
        "locations": locations,
        "control_measures": {
            "boundaries": [],
            "phase_lines": [],
            "objectives": objectives_cm,
            "other": [],
        },
        "tasks": tasks,
        "sustainment": {
            "classes_of_supply": [],
            "maintenance": "",
            "medical": "",
            "personnel": "",
        },
        "command_and_signal": {
            "headquarters": hqs,
            "communications": {
                "frequencies": [],
                "codewords": [],
                "radio_silence": radio_silence,
            },
        },
        # Direct Dual-Payload Compatibility
        "oodb_v2": record,
        "records": single_command_records,
        "provenance": provenance or {},
        "flags": [asdict(e) if hasattr(e, "__dataclass_fields__") else str(e) for e in (errors or [])],
    }

    return opord_doc


def single_command_to_tasking_record(extracted_13_fields: Dict[str, Any]) -> Dict[str, Any]:
    """
    Maps the 13 DRDO single-command fields into an OODB v2 TaskingRow object.
    """
    return {
        "Phaseno": extracted_13_fields.get("Phaseno") or 1,
        "UnitName": extracted_13_fields.get("UnitName") or "",
        "Task": extracted_13_fields.get("Task") or "",
        "RelatedTo": extracted_13_fields.get("RelatedTo") or "",
        "RelatedToPuropse": extracted_13_fields.get("RelatedToPuropse") or "",
        "Related from": extracted_13_fields.get("Related from") or "",
        "Objective": extracted_13_fields.get("Objective") or "",
        "TimingType": extracted_13_fields.get("TimingType") or "",
        "Timing": extracted_13_fields.get("DTG") or "",
        "Duration": None,
        "Formation": extracted_13_fields.get("Formation") or "",
        "StartLoc": extracted_13_fields.get("StartLoc") or "",
        "Success Signal": extracted_13_fields.get("Success Signal") or "",
        "Remarks": extracted_13_fields.get("Remarks") or "",
    }
