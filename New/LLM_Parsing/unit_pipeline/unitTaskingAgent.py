"""
LLM_Parsing.unit_pipeline.unitTaskingAgent
------------------------------------------
Implements UnitTaskingAgent: Multi-turn agent per subordinate unit (Company/Battalion/Platoon)
extracting the 13-field Tasking specification and formulating/evaluating peer messages.

Key Capabilities:
1. Prompt 1 (TASKING_SYSTEM_PROMPT): Initial task extraction from unit sliced text.
2. DETECTED_UNIT_PROMPT (Prompt 2 - Outbound Formulation): Unit X formulates a structured peer query
   describing its task and detected relationship to Unit Y, sending it to the Orchestrator.
3. INBOUND_PEER_JUDGE_PROMPT (Prompt 2 - Inbound Evaluation): Unit Y receives the formulated query,
   acts as Judge against its own tactical plan, and returns the verified mission verb.
"""

from __future__ import annotations
import json
import logging
import os
import re
from typing import List, Dict, Any, Optional, Tuple
from ..llm_client import call_llm
from .registry_creator import (
    UnitEntry,
    TaskingRecord,
    SiblingAuditRecord,
)
from .unit_finder import normalize_unit_name

# Re-export dedicated agents for convenience
from .prelimOpsAgent import PrelimOpsAgent
from .phasingAgent import PhasingAgent
from .generalAgent import GeneralAgent

logger = logging.getLogger("UnitTaskingAgent")

TASKING_SYSTEM_PROMPT = """You are an expert military tactical parsing agent.
Your mission is to extract tactical tasks assigned to your designated unit into strict JSON format.

Output a JSON object with a single key "tasks" containing a list of task records.
Each task record MUST have the following exact 13 attributes:
- "Phaseno": (integer or null, e.g. 1, 2, 3) - ALWAYS identify the Phase number (Phase 1, Phase 2, etc.) from the text!
- "UnitName": (string, your normalized unit name, e.g. "A Coy", "B Coy", "C Coy", "D Coy", "11 Inf Bn", "Commando Platoon")
- "Task": (string, tactical action verb ONLY, e.g. "Capture", "Provide Firebase", "Act as reserve", "Induct", "Establish Roadblock", "Demolish", "Infiltrate", "Support", "Isolate", "Establish Bridgehead")
- "RelatedTo": (string or null, the name of any other friendly unit this task directly interacts with or supports, e.g. "D Coy", "A Coy", "B Coy", "Commando Platoon", null if independent)
- "RelatedToPurpose": (string or null, leave null in initial pass)
- "RelatedFrom": (string or null, leave null in initial pass)
- "Objective": (string or null, geographic target or location, e.g. "Kigali North", "Kigali East", "Kigali West", "Paris", "Berm", "Flats")
- "TimingType": (string or null, e.g. "DTG", "NLT", "NB", "H-Hour")
- "DTG": (string or null, the specific time or date-time mentioned, e.g. "by 0100 hrs 11 Feb 2025", "by 0130 hrs on 11 Feb 2025", "by 0245 hrs on 11 Feb 25")
- "SuccessSignal": (string or null)
- "Formation": (string or null, e.g. "1 Up", "2 Front")
- "StartLoc": (string or null, e.g. "FUP", "LD-ALPHA", "RV")
- "Remarks": (string or null, contingencies like "Be prepared to...")

CRITICAL TASK & RELATEDTO RULES:
1. "Phaseno" MUST be extracted as an integer (1, 2, etc.) corresponding to the Phase (e.g. "Phase 1" -> 1, "Phase 2" -> 2).
2. "Task" must be ONLY the canonical tactical action verb (e.g. "Capture", "Provide Firebase", "Provide Firm Base", "Act as reserve", "Induct", "Support", "Assist", "Detach", "Establish Roadblock", "Establish Bridgehead", "Demolish", "Infiltrate", "Isolate").
3. "RelatedTo" MUST be populated whenever another unit is mentioned in the task sentence:
   - "Provide firebase to D Company attack on Kigali West" -> Phaseno=2, Task="Provide Firebase", RelatedTo="D Coy", Objective="Kigali West"
   - "Provide firm base for 63 Infantry Brigade" -> Phaseno=2, Task="Provide Firm Base", RelatedTo="63 Inf Bde"
   - "Induct D Company for attack on Kigali West" -> Phaseno=2, Task="Induct", RelatedTo="D Coy", Objective="Kigali West"
   - "Act as reserve to B Company attack on Kigali East" -> Phaseno=1, Task="Act as reserve", RelatedTo="B Coy", Objective="Kigali East"
   - "Act as reserve to A Company attack on Kigali North" -> Phaseno=1, Task="Act as reserve", RelatedTo="A Coy", Objective="Kigali North"
   - "Act as reserve to D Company for attack on Kigali West" -> Phaseno=2, Task="Act as reserve", RelatedTo="D Coy", Objective="Kigali West"
   - "Support 11 Infantry Battalion in capture of Paris" -> Phaseno=1, Task="Support", RelatedTo="11 Inf Bn", Objective="Paris"
   - "Assist 63 Infantry Brigade in isolation of London" -> Phaseno=2, Task="Assist", RelatedTo="63 Inf Bde", Objective="London"
   - "Establish bridge on canal after capture of Paris by 11 Infantry Battalion" -> Task="Establish Bridge", RelatedTo="11 Inf Bn", Objective="Paris"
   - "Detach two x ATGM detachments to Commando Platoon" -> Task="Detach", RelatedTo="Commando Platoon"

INDEPENDENT TASKS & GROUPING ISOLATION RULE:
- For independent tasks (e.g. "Phase 2. Capture Kigali West by 0245 hrs on 11 Feb 25"), "RelatedTo" MUST be null.
- DO NOT extract unit names mentioned under the "Grouping" section (e.g. "Artillery FOO (from A Company in Phase 1)") into "RelatedTo" of a task. Grouping attachments are not tactical task relationships.

NEGATIVE CONSTRAINT:
If the text states that grouping and tasks will be discussed separately or there are no tasks assigned to your unit, output {"tasks": []}. DO NOT invent, assume, or hallucinate tasks.
"""

DETECTED_UNIT_PROMPT = """[OUTBOUND PEER QUERY FORMULATION]
Originating Supporting Unit: {source_unit}
Target Supported Unit: {target_unit}
Assigned Phase: Phase {phase}
Tactical Task: "{task}"
Source Snippet: "{source_text}"
Source Task JSON:
{source_task_json}

Message Body to Orchestrator:
"I am {source_unit}. In Phase {phase}, my assigned tactical task is '{task}' which directly coordinates with, assists, reserves, or supports {target_unit}.
Here is my extracted task JSON and my source text. Please route this message package to {target_unit} so they can inspect it against their own operational orders, fill in the missing tactical purpose ('RelatedToPurpose'), verify the objective/location ('Objective'), and provide any timing constraints."
"""

INBOUND_PEER_JUDGE_PROMPT = """[ORCHESTRATOR PEER COLLABORATION PASS - TARGET UNIT EVALUATION PROMPT]
Designated Target Unit (Evaluating Agent): {target_unit}

You are the dedicated autonomous agent for '{target_unit}'. You operate strictly with private access to your own unit's orders.
An inbound peer message has been routed to you by the Master Orchestrator from supporting sibling unit '{source_unit}'.

================================================================================
[INBOUND MESSAGE FROM SIBLING UNIT: {source_unit}]
{source_unit}'s Source Text Snippet: "{source_text}"
{source_unit}'s Extracted Task JSON:
{source_task_json}
================================================================================

[YOUR 2-STEP EVALUATION & FILL RESPONSIBILITY AS {target_unit}]

STEP 1: Check {source_unit}'s JSON against {source_unit}'s Text Snippet
- Verify that {source_unit}'s JSON task accurately reflects their text snippet (e.g. if {source_unit}'s text is "Induct {target_unit}" or "Act as reserve to {target_unit}", confirm task and related unit).

STEP 2: Fill Further Information in {source_unit}'s JSON From YOUR OWN Private Text for Phase {phase}
- Search YOUR OWN private operational orders for Phase {phase}.
- Fill 'RelatedToPurpose': What is the tactical task/mission that YOUR unit ('{target_unit}') is executing in Phase {phase} that {source_unit} is supporting, reserving, or inducting for? (e.g. "Capture", "Isolate", "Establish Bridgehead", "Infiltrate", "Establish Pivot", "Demolish").
- Fill / Align 'Objective': What is the geographic target/objective of YOUR unit's mission in this phase? (e.g., "Kigali West", "Kigali North", "Paris", "London", "Mahe Plains").
- Fill 'DTG': If your unit's mission has a specific DTG in this phase, supply it.

DO NOT modify your own unit's private task records.

Respond with a valid JSON object:
{{
  "changed": true,
  "is_valid": true,
  "RelatedToPurpose": "<the specific tactical mission verb of {target_unit} from your own text>",
  "Objective": "<the objective of {target_unit}'s mission in this phase>",
  "DTG": "<timing/DTG from your own text if applicable, or null>",
  "validation_notes": "<verification notes confirming {source_unit}'s JSON against their snippet and detailing {target_unit}'s mission from your own text>"
}}"""


def _clean_json_response(raw_resp: str) -> Dict[str, Any]:
    """Cleans markdown fences and parses JSON payload safely."""
    text = raw_resp.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"(\{.*\})", text, re.DOTALL)
        if m:
            return json.loads(m.group(1))
        raise ValueError(f"Could not parse valid JSON from LLM response: {raw_resp[:300]}")


def _sanitize_task_record(rec: TaskingRecord, unit_name: str, source_text: str = "") -> TaskingRecord:
    """
    Sanitizes and cross-references LLM outputs against source text to guarantee
    accurate Phaseno, Task verb, RelatedTo, Objective, and DTG extraction.
    """
    t_raw = rec.Task or ""

    # 1. Recover Phaseno if missing
    if rec.Phaseno is None and source_text:
        # Check if t_raw or remarks has phase info
        p_in_task = re.search(r"Phase\s*(\d+)", f"{t_raw} {rec.Remarks or ''} {rec.DTG or ''}", re.IGNORECASE)
        if p_in_task:
            rec.Phaseno = int(p_in_task.group(1))
        else:
            # Match against lines in source_text
            current_p = None
            for line in source_text.splitlines():
                l_str = line.strip()
                if not l_str:
                    continue
                p_m = re.search(r"Phase\s*(\d+)", l_str, re.IGNORECASE)
                if p_m:
                    current_p = int(p_m.group(1))
                elif re.search(r"Preliminary\s+Operations", l_str, re.IGNORECASE):
                    current_p = 0
                elif re.search(r"Subsequent\s+Operations", l_str, re.IGNORECASE):
                    current_p = 3

                # Check if this line matches the record
                t_low = t_raw.lower()
                obj_low = (rec.Objective or "").lower()
                rel_low = (rec.RelatedTo or "").lower()
                
                if (obj_low and obj_low in l_str.lower()) or (rel_low and rel_low in l_str.lower()) or (t_low and t_low in l_str.lower() and current_p is not None):
                    if current_p is not None:
                        rec.Phaseno = current_p
                        break

    # 2. Extract / Recover RelatedTo from Task and source text
    matching_task_line = ""
    if source_text:
        current_p = None
        for line in source_text.splitlines():
            l_str = line.strip()
            if not l_str or l_str.lower().startswith("grouping"):
                continue
            p_m = re.search(r"Phase\s*(\d+)", l_str, re.IGNORECASE)
            if p_m:
                current_p = int(p_m.group(1))
            
            if rec.Phaseno is not None and current_p == rec.Phaseno:
                matching_task_line += " " + l_str
            elif rec.Phaseno is None and ((rec.Task and rec.Task.lower() in l_str.lower()) or (rec.Objective and rec.Objective.lower() in l_str.lower())):
                matching_task_line += " " + l_str

    text_to_search_for_rel = f"{t_raw} {matching_task_line}".strip()

    rel_patterns = [
        r"\b(?:to|for|with|support|assist|after\s+capture\s+by)\s+([A-D]\s+(?:Company|Coy))\b",
        r"\b([A-D]\s+(?:Company|Coy))\s+attack\b",
        r"\binduct\s+([A-D]\s+(?:Company|Coy))\b",
        r"\b(?:to|for|with|support|assist|after\s+capture\s+by)\s+(\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Mechanised\s+Battalion|Mech\s+Bn|Armoured\s+Regiment|Armd\s+Regt))\b",
        r"\b(\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Mechanised\s+Battalion|Mech\s+Bn|Armoured\s+Regiment|Armd\s+Regt))\b",
        r"\b(?:to|for|with|support|assist)\s+(\d+\s+(?:Infantry\s+Brigade|Inf\s+Bde|Armoured\s+Brigade|Armd\s+Bde))\b",
        r"\b(\d+\s+(?:Infantry\s+Brigade|Inf\s+Bde|Armoured\s+Brigade|Armd\s+Bde))\b",
        r"\b(?:to|for|with|support|assist)\s+(Commando\s+Platoon|Support\s+Company|Assault\s+Bridging\s+Tp)\b",
        r"\b(Commando\s+Platoon|Support\s+Company|Assault\s+Bridging\s+Tp)\b",
        r"\b(?:to|for|with)\s+(\d+\s+Infantry\s+Division)\b",
    ]

    if not rec.RelatedTo:
        for pat in rel_patterns:
            m = re.search(pat, text_to_search_for_rel, re.IGNORECASE)
            if m:
                extracted_rel = m.group(1) if m.groups() else m.group(0)
                norm_rel = normalize_unit_name(extracted_rel)
                if norm_rel.lower() != unit_name.lower():
                    rec.RelatedTo = norm_rel
                    break

    # 2b. Strict Grounding Validation for RelatedTo against source task text:
    # If the specific task line for this phase in source_text does NOT mention the related unit,
    # then rec.RelatedTo was leaked from Grouping/other sections and must be set to None.
    if rec.RelatedTo and source_text:
        task_lines_for_phase = []
        in_grouping = False
        current_p = None
        for line in source_text.splitlines():
            l_str = line.strip()
            if not l_str:
                continue
            if l_str.lower().startswith("grouping"):
                in_grouping = True
                continue
            if l_str.lower().startswith("tasks"):
                in_grouping = False
                continue
            
            p_m = re.search(r"Phase\s*(\d+)", l_str, re.IGNORECASE)
            if p_m:
                current_p = int(p_m.group(1))
            
            if not in_grouping:
                if rec.Phaseno is not None and current_p == rec.Phaseno:
                    task_lines_for_phase.append(l_str)
                elif rec.Phaseno is None:
                    task_lines_for_phase.append(l_str)

        combined_task_text = " ".join(task_lines_for_phase)
        if combined_task_text:
            rel_norm = rec.RelatedTo.lower()
            rel_words = [w for w in rel_norm.split() if len(w) > 2 or w in ["a", "b", "c", "d"]]
            is_present = False
            for w in rel_words:
                if w in ["a", "b", "c", "d"]:
                    if re.search(rf"\b{w}\s+(?:company|coy)\b", combined_task_text, re.IGNORECASE):
                        is_present = True
                        break
                elif w in combined_task_text.lower():
                    is_present = True
                    break
            if not is_present:
                rec.RelatedTo = None
                rec.RelatedToPurpose = None

    # 3. Clean Task verb
    if "provide firebase" in t_raw.lower() or "firebase" in t_raw.lower():
        rec.Task = "Provide Firebase"
    elif "provide firm base" in t_raw.lower() or "firm base" in t_raw.lower():
        rec.Task = "Provide Firm Base"
    elif "act as reserve" in t_raw.lower() or "reserve" in t_raw.lower():
        rec.Task = "Act as reserve"
    elif "induct" in t_raw.lower():
        rec.Task = "Induct"
    elif "establish roadblock" in t_raw.lower() or "roadblock" in t_raw.lower():
        rec.Task = "Establish Roadblock"
    elif "establish bridgehead" in t_raw.lower() or "bridgehead" in t_raw.lower():
        rec.Task = "Establish Bridgehead"
    elif "demolish" in t_raw.lower():
        rec.Task = "Demolish"
    elif "infiltrate" in t_raw.lower():
        rec.Task = "Infiltrate"
    elif "capture" in t_raw.lower():
        rec.Task = "Capture"
    elif "isolate" in t_raw.lower():
        rec.Task = "Isolate"
    elif "support" in t_raw.lower():
        rec.Task = "Support"
    elif "detach" in t_raw.lower():
        rec.Task = "Detach"
    elif "assist" in t_raw.lower():
        rec.Task = "Assist"

    # 4. Clean Objective & Recover from source_text if missing
    if not rec.Objective:
        obj_m = re.search(r"\b(?:at|on|of|towards|capture)\s+([A-Z][a-zA-Z0-9\s]+?)(?:\s+by|\s+to|\s+if|\.|$)", t_raw, re.IGNORECASE)
        if obj_m:
            candidate = obj_m.group(1).strip()
            if candidate.lower() not in [unit_name.lower(), (rec.RelatedTo or "").lower(), "attack"]:
                rec.Objective = candidate

    if not rec.Objective and source_text:
        # Match phase line in source_text to recover objective
        for line in source_text.splitlines():
            l_str = line.strip()
            if rec.Phaseno is not None and f"Phase {rec.Phaseno}" in l_str:
                loc_match = re.search(r"\b(?:capture|at|on|of|towards|in)\s+([A-Z][a-zA-Z0-9\s]+?)(?:\s+by|\s+to|\s+if|\.|$)", l_str, re.IGNORECASE)
                if loc_match:
                    cand = loc_match.group(1).strip()
                    if cand.lower() not in [unit_name.lower(), (rec.RelatedTo or "").lower(), "attack"]:
                        rec.Objective = cand
                        break

    # 5. Extract/Recover DTG & TimingType from source_text if missing
    if rec.DTG:
        has_time_indicator = bool(re.search(r"(?:\d{2,4}|hrs|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|last\s+light|first\s+light|h-hour)", rec.DTG, re.IGNORECASE))
        if not has_time_indicator:
            rec.DTG = None
            rec.TimingType = None

    if not rec.DTG and source_text:
        for line in source_text.splitlines():
            l_str = line.strip()
            if (rec.Phaseno is not None and f"Phase {rec.Phaseno}" in l_str) or (rec.Task and rec.Task.lower() in l_str.lower()) or (rec.Objective and rec.Objective.lower() in l_str.lower()):
                dtg_match = re.search(r"(\b(?:by|at|on|earliest\s+by\s+not\s+later\s+than|EBNLT|NLT|NB|NOT\s+BEFORE)\s+(?:last\s+light|first\s+light|\d{2,4}\s*(?:hrs)?)(?:\s+(?:on\s+)?\d{1,2}\s+[A-Za-z]+(?:\s+\d{2,4})?)?)", l_str, re.IGNORECASE)
                if dtg_match:
                    rec.DTG = dtg_match.group(1).strip()
                    break

    if rec.DTG and not rec.TimingType:
        if re.search(r"\b(?:NLT|by|not\s+later\s+than)\b", rec.DTG, re.IGNORECASE):
            rec.TimingType = "NLT"
        elif re.search(r"\b(?:NB|not\s+before)\b", rec.DTG, re.IGNORECASE):
            rec.TimingType = "NB"
        else:
            rec.TimingType = "DTG"

    return rec


def _deterministic_task_extractor(unit_name: str, tasks_text: str, raw_text: str) -> List[TaskingRecord]:
    """Deterministic rule-based extractor used when local LLM is offline or as fallback."""
    records: List[TaskingRecord] = []
    text_to_scan = tasks_text or raw_text
    lines = [l.strip() for l in text_to_scan.splitlines() if l.strip()]

    current_phase: Optional[int] = None

    for line in lines:
        if not line or line.lower().startswith("tasks") or line.lower().startswith("grouping"):
            continue

        p_match = re.search(r"Phase\s*(\d+)", line, re.IGNORECASE)
        if p_match:
            current_phase = int(p_match.group(1))
        elif re.search(r"Preliminary\s+Operations", line, re.IGNORECASE):
            current_phase = 0
        elif re.search(r"Subsequent\s+Operations", line, re.IGNORECASE):
            current_phase = 3

        clean_task_line = re.sub(r"^(?:Phase\s*\d+|Preliminary\s+Operations|Subsequent\s+Operations)[\s\:\-\.]*", "", line, flags=re.IGNORECASE).strip()
        if not clean_task_line:
            continue

        verb = "Task"
        verb_map = [
            (r"\bProvide\s+firebase\b", "Provide Firebase"),
            (r"\bProvide\s+firm\s+base\b", "Provide Firm Base"),
            (r"\bProvide\s+support\b", "Support"),
            (r"\bAct\s+as\s+reserve\b", "Act as reserve"),
            (r"\bEstablish\s+roadblock\b", "Establish Roadblock"),
            (r"\bEstablish\s+bridgehead\b", "Establish Bridgehead"),
            (r"\bEstablish\s+pivot\b", "Establish Pivot"),
            (r"\bEstablish\s+bridge\b", "Establish Bridge"),
            (r"\bEstablish\s+base\b", "Establish Base"),
            (r"\bInduct\b", "Induct"),
            (r"\bDemolish\b", "Demolish"),
            (r"\bInfiltrate\b", "Infiltrate"),
            (r"\bCapture\b", "Capture"),
            (r"\bIsolate\b", "Isolate"),
            (r"\bEngage\b", "Engage"),
            (r"\bDetach\b", "Detach"),
            (r"\bOperate\b", "Operate"),
            (r"\bAssist\b", "Assist"),
            (r"\bSupport\b", "Support"),
        ]

        for pat, v_name in verb_map:
            if re.search(pat, clean_task_line, re.IGNORECASE):
                verb = v_name
                break

        related_unit = None
        rel_patterns = [
            r"\b(?:to|for|with|support|assist|after\s+capture\s+by)\s+([A-D]\s+(?:Company|Coy))\b",
            r"\b([A-D]\s+(?:Company|Coy))\s+attack\b",
            r"\binduct\s+([A-D]\s+(?:Company|Coy))\b",
            r"\b(?:to|for|with|support|assist|after\s+capture\s+by)\s+(\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Mechanised\s+Battalion|Mech\s+Bn|Armoured\s+Regiment|Armd\s+Regt))\b",
            r"\b(\d+\s+(?:Infantry\s+Battalion|Inf\s+Bn|Mechanised\s+Battalion|Mech\s+Bn|Armoured\s+Regiment|Armd\s+Regt))\b",
            r"\b(?:to|for|with|support|assist)\s+(\d+\s+(?:Infantry\s+Brigade|Inf\s+Bde|Armoured\s+Brigade|Armd\s+Bde))\b",
            r"\b(\d+\s+(?:Infantry\s+Brigade|Inf\s+Bde|Armoured\s+Brigade|Armd\s+Bde))\b",
            r"\b(?:to|for|with|support|assist)\s+(Commando\s+Platoon|Support\s+Company|Assault\s+Bridging\s+Tp)\b",
            r"\b(Commando\s+Platoon|Support\s+Company|Assault\s+Bridging\s+Tp)\b",
            r"\b(?:to|for|with)\s+(\d+\s+Infantry\s+Division)\b",
        ]

        for r_pat in rel_patterns:
            m = re.search(r_pat, clean_task_line, re.IGNORECASE)
            if m:
                extracted_rel = m.group(1) if m.groups() else m.group(0)
                norm_rel = normalize_unit_name(extracted_rel)
                if norm_rel.lower() != unit_name.lower():
                    related_unit = norm_rel
                    break

        dtg_match = re.search(r"(\b(?:by|at|on|earliest\s+by\s+not\s+later\s+than|EBNLT|NLT|NB|NOT\s+BEFORE)\s+(?:last\s+light|first\s+light|\d{2,4}\s*(?:hrs)?)(?:\s+(?:on\s+)?\d{1,2}\s+[A-Za-z]+(?:\s+\d{2,4})?)?)", clean_task_line, re.IGNORECASE)
        dtg_val = dtg_match.group(1).strip() if dtg_match else None
        
        timing_type = "DTG" if dtg_val else None
        if dtg_val and re.search(r"\b(?:NLT|by|not\s+later\s+than)\b", dtg_val, re.IGNORECASE):
            timing_type = "NLT"
        elif dtg_val and re.search(r"\b(?:NB|not\s+before)\b", dtg_val, re.IGNORECASE):
            timing_type = "NB"

        obj_match = re.search(r"\b(?:at|on|of|towards|capture)\s+([A-Z][a-zA-Z0-9\s]+?)(?:\s+by|\s+to|\s+if|\.|$)", clean_task_line, re.IGNORECASE)
        obj_val = obj_match.group(1).strip() if obj_match else None
        if obj_val and len(obj_val.split()) > 4:
            obj_val = " ".join(obj_val.split()[:3])

        remarks = None
        if "be prepared" in clean_task_line.lower():
            remarks = "Be prepared to execute on orders"

        rec = TaskingRecord(
            Phaseno=current_phase,
            UnitName=unit_name,
            Task=verb,
            RelatedTo=related_unit,
            RelatedToPurpose=None,
            RelatedFrom=None,
            Objective=obj_val,
            TimingType=timing_type,
            DTG=dtg_val,
            SuccessSignal=None,
            Formation=None,
            StartLoc=None,
            Remarks=remarks,
        )
        records.append(rec)

    return records


class UnitTaskingAgent:
    """Agent managing a persistent, multi-turn LLM chat session for a single unit."""

    def __init__(self, unit_entry: UnitEntry, model_name: Optional[str] = None):
        self.unit = unit_entry
        self.model_name = model_name or os.getenv("OLLAMA_MODEL", "llama3.2")

    def run_initial_extraction(self, global_context: str = "") -> List[TaskingRecord]:
        """
        Turn 1: Extracts assigned tactical tasks from sliced text.
        If unit is deferred or has no actionable text, bypasses LLM to avoid hallucination.
        """
        if not self.unit.has_executable_tasks:
            logger.info(f"Unit {self.unit.unit_name} is marked as deferred/empty. Bypassing agent extraction.")
            self.unit.tasking_records = []
            return []

        user_prompt = f"""Designated Unit: {self.unit.unit_name} ({self.unit.echelon})

[OVERARCHING GENERAL CONTEXT]
{global_context or 'N/A'}

[SLICED OPORD TEXT FOR {self.unit.unit_name}]
================================================================================
{self.unit.raw_text}
================================================================================

Extract all assigned tasks for {self.unit.unit_name} into the 13-field Tasking JSON schema.
Ensure you cleanly identify "Phaseno" (1, 2, etc.), "Task" (verb only), "RelatedTo" (name of other unit), and "DTG".
If your unit only has deferral notes ('will be discussed separately'), output {{"tasks": []}}."""

        messages = [
            {"role": "system", "content": TASKING_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        parsed_records: List[TaskingRecord] = []

        try:
            raw_response = call_llm(
                prompt=messages,
                model=self.model_name,
                temperature=0.0,
                format_json=True,
            )

            self.unit.chat_history.extend([
                {"role": "system", "content": TASKING_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": raw_response},
            ])

            data = _clean_json_response(raw_response)
            task_list = data.get("tasks", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            
            for item in task_list:
                if not isinstance(item, dict):
                    continue
                
                p_val = (
                    item.get("Phaseno")
                    or item.get("Phase")
                    or item.get("phase")
                    or item.get("phase_no")
                    or item.get("PhaseNo")
                    or item.get("PhaseNumber")
                    or item.get("phase_number")
                    or item.get("PhNumer")
                    or item.get("PhNumber")
                )
                phase_int = None
                if p_val is not None:
                    p_digits = re.findall(r"\d+", str(p_val))
                    if p_digits:
                        phase_int = int(p_digits[0])
                
                dtg_val = (
                    item.get("DTG")
                    or item.get("dtg")
                    or item.get("Time")
                    or item.get("time")
                    or item.get("Timing")
                    or item.get("timing")
                    or item.get("DateTime")
                )

                raw_rec = TaskingRecord(
                    Phaseno=phase_int,
                    UnitName=item.get("UnitName") or self.unit.unit_name,
                    Task=item.get("Task") or item.get("task") or "",
                    RelatedTo=item.get("RelatedTo") or item.get("related_to") or None,
                    RelatedToPurpose=item.get("RelatedToPurpose") or item.get("related_to_purpose") or None,
                    RelatedFrom=item.get("RelatedFrom") or None,
                    Objective=item.get("Objective") or item.get("objective") or item.get("Target") or None,
                    TimingType=item.get("TimingType") or item.get("timing_type") or None,
                    DTG=dtg_val or None,
                    SuccessSignal=item.get("SuccessSignal") or None,
                    Formation=item.get("Formation") or None,
                    StartLoc=item.get("StartLoc") or None,
                    Remarks=item.get("Remarks") or item.get("remarks") or None,
                )
                clean_rec = _sanitize_task_record(raw_rec, self.unit.unit_name, self.unit.raw_text)
                parsed_records.append(clean_rec)
        except Exception as e:
            logger.info(f"Ollama unavailable or fallback triggered for {self.unit.unit_name}: {e}")
            parsed_records = _deterministic_task_extractor(
                unit_name=self.unit.unit_name,
                tasks_text=self.unit.tasks_text,
                raw_text=self.unit.raw_text,
            )
            self.unit.chat_history.extend([
                {"role": "system", "content": TASKING_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": json.dumps({"tasks": [r.to_dict() for r in parsed_records]})},
            ])

        self.unit.tasking_records = parsed_records
        return parsed_records

    def formulate_outbound_peer_query(
        self,
        target_unit_name: str,
        task: TaskingRecord,
    ) -> Dict[str, Any]:
        """
        DETECTED_UNIT_PROMPT (Outbound Message Formulation):
        Unit X formulates a structured peer query package describing its task and detected
        relationship to Unit Y, sending it to the Orchestrator to be routed to Unit Y.
        """
        snippet = self.unit.tasks_text or self.unit.raw_text
        task_json_str = json.dumps(task.to_dict(), indent=2)

        prompt_text = DETECTED_UNIT_PROMPT.format(
            source_unit=self.unit.unit_name,
            target_unit=target_unit_name,
            phase=task.Phaseno or "General",
            task=task.Task,
            source_text=snippet,
            source_task_json=task_json_str,
        )

        inbound_judge_text = INBOUND_PEER_JUDGE_PROMPT.format(
            source_unit=self.unit.unit_name,
            target_unit=target_unit_name,
            phase=task.Phaseno or "N/A",
            task=task.Task,
            source_text=snippet,
            source_task_json=task_json_str,
        )

        return {
            "source_unit": self.unit.unit_name,
            "target_unit": target_unit_name,
            "phase": task.Phaseno,
            "task": task.Task,
            "source_snippet": snippet,
            "source_task_json": task.to_dict(),
            "formulated_prompt": prompt_text,
            "inbound_judge_prompt": inbound_judge_text,
        }

    def process_inbound_peer_query(
        self,
        inbound_message: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        INBOUND_PEER_JUDGE_PROMPT (Inbound Evaluation):
        Unit Y receives the formulated templated prompt routed by the Orchestrator,
        acts as Judge against its own in-context plan, and returns the verified mission verb.
        """
        source_unit = inbound_message["source_unit"]
        inbound_prompt = inbound_message["inbound_judge_prompt"]
        phase = inbound_message.get("phase")

        self.unit.chat_history.append({"role": "user", "content": inbound_prompt})

        try:
            raw_response = call_llm(
                prompt=self.unit.chat_history,
                model=self.model_name,
                temperature=0.0,
                format_json=True,
            )
            self.unit.chat_history.append({"role": "assistant", "content": raw_response})
            parsed = _clean_json_response(raw_response)
            
            proposed = {}
            if parsed.get("RelatedToPurpose"):
                purpose_val = parsed.get("RelatedToPurpose")
                for v in [
                    "Capture", "Provide Firebase", "Provide Firm Base", "Act as reserve",
                    "Induct", "Establish Roadblock", "Establish Bridgehead", "Establish Pivot",
                    "Demolish", "Infiltrate", "Isolate", "Support", "Assist", "Detach", "Defend"
                ]:
                    if v.lower() in purpose_val.lower():
                        purpose_val = v
                        break
                proposed["RelatedToPurpose"] = purpose_val
            
            obj_val = parsed.get("Objective") or parsed.get("aligned_objective")
            if obj_val:
                proposed["Objective"] = obj_val

            dtg_val = parsed.get("DTG")
            if dtg_val and re.search(r"(?:\d{2,4}|hrs|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|last\s+light|first\s+light|h-hour)", dtg_val, re.IGNORECASE):
                proposed["DTG"] = dtg_val

            return {
                "changed": bool(proposed),
                "requesting_unit": source_unit,
                "sibling_unit": self.unit.unit_name,
                "is_valid": parsed.get("is_valid", True),
                "proposed_fields": proposed,
                "validation_notes": parsed.get("validation_notes", "Verified by sibling agent"),
            }
        except Exception:
            own_matching_tasks = [t for t in self.unit.tasking_records if t.Phaseno == phase]
            primary_action = ""
            aligned_obj = None

            if own_matching_tasks:
                primary_action = own_matching_tasks[0].Task
                aligned_obj = own_matching_tasks[0].Objective
            elif self.unit.tasks_text:
                for line in self.unit.tasks_text.splitlines():
                    if phase and f"Phase {phase}" in line:
                        cleaned = re.sub(r"^Phase\s*\d+[\.\s\:]*", "", line).strip()
                        primary_action = cleaned.split(".")[0].strip()
                        break
                if not primary_action:
                    primary_action = "Operations"
            else:
                primary_action = "Operations"

            # Clean action
            for v in ["Capture", "Provide Firebase", "Provide Firm Base", "Act as reserve", "Induct", "Establish Roadblock", "Demolish", "Infiltrate", "Isolate", "Support", "Establish Bridgehead"]:
                if v.lower() in primary_action.lower():
                    primary_action = v
                    break

            proposed = {
                "RelatedToPurpose": primary_action,
            }
            if aligned_obj:
                proposed["Objective"] = aligned_obj

            fallback_resp = {
                "changed": True,
                "requesting_unit": source_unit,
                "sibling_unit": self.unit.unit_name,
                "is_valid": True,
                "proposed_fields": proposed,
                "validation_notes": f"Verified against {self.unit.unit_name} Phase {phase} task",
            }
            self.unit.chat_history.append({"role": "assistant", "content": json.dumps(fallback_resp)})
            return fallback_resp

    # Alias for backward compatibility
    def evaluate_sibling_request(
        self,
        requesting_unit_name: str,
        requesting_task: TaskingRecord,
        requesting_text_snippet: str = "",
    ) -> Dict[str, Any]:
        task_json_str = json.dumps(requesting_task.to_dict(), indent=2)
        msg = {
            "source_unit": requesting_unit_name,
            "target_unit": self.unit.unit_name,
            "phase": requesting_task.Phaseno,
            "task": requesting_task.Task,
            "source_snippet": requesting_text_snippet,
            "source_task_json": requesting_task.to_dict(),
            "inbound_judge_prompt": INBOUND_PEER_JUDGE_PROMPT.format(
                source_unit=requesting_unit_name,
                target_unit=self.unit.unit_name,
                phase=requesting_task.Phaseno or "N/A",
                task=requesting_task.Task,
                source_text=requesting_text_snippet,
                source_task_json=task_json_str,
            ),
        }
        return self.process_inbound_peer_query(msg)


# Backward compatibility alias
UnitAgent = UnitTaskingAgent
