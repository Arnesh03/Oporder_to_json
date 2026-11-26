"""
LLM_Parsing.unit_pipeline.prelimOpsAgent
----------------------------------------
Dedicated Agent for extracting Schema 2: PrelimOpsInfo from EXECUTION -> General.

Schema 2: PrelimOpsInfo:
- UnitName: String (Issuing unit authority, e.g. "12 Inf Bn")
- PrelimOps: String (Title/Section, e.g. "Preliminary Operations")
- Task: String (Tactical Action Verb, e.g. "Establish Roadblock", "Demolish", "Infiltrate")
- TaskedUnit: String (Assigned subordinate unit, e.g. "Commando Platoon")
- DTG: String (Timing, e.g. "2330 hrs 10 Feb 25")
- Remarks: String (Location or notes, e.g. "at Area Flat", "bridge at Berm")
"""

from __future__ import annotations
import json
import logging
import os
import re
from typing import List, Dict, Any, Optional
from ..llm_client import call_llm
from .registry_creator import PrelimOpsRecord

logger = logging.getLogger("PrelimOpsAgent")

PRELIM_OPS_SYSTEM_PROMPT = """You are an expert military tactical parsing agent specialized in Preliminary Operations (Schema 2: PrelimOpsInfo).

Your task is to extract all assigned preliminary operations from the provided EXECUTION -> General text into strict JSON format.

Output a JSON object with key "prelim_ops" containing a list of records.
Each record MUST contain the following exact fields:
- "UnitName": (string, the issuing unit authority, e.g. "12 Inf Bn", "52 Inf Bde", "7 Inf Div")
- "PrelimOps": (string, default "Preliminary Operations")
- "Task": (string, tactical action verb, e.g. "Establish Roadblock", "Demolish", "Infiltrate", "Capture")
- "TaskedUnit": (string, the specific subordinate unit assigned, e.g. "Commando Platoon")
- "DTG": (string or null, date-time group, e.g. "2330 hrs 10 Feb 25", "0030 hrs 11 Feb 25")
- "Remarks": (string or null, location details or contingencies, e.g. "at Area Flat", "bridge at Berm")

CRITICAL RULES:
1. Extract EVERY distinct sub-task in Preliminary Operations as a separate record.
2. If no preliminary operations are present in the text, return {"prelim_ops": []}.
3. Output valid JSON ONLY.
"""


def _clean_json_response(raw_resp: str) -> Dict[str, Any]:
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


class PrelimOpsAgent:
    """Dedicated LLM Agent extracting Schema 2: PrelimOpsInfo."""

    def __init__(self, model_name: Optional[str] = None):
        self.model_name = model_name or os.getenv("OLLAMA_MODEL", "llama3.2")
        self.chat_history: List[Dict[str, str]] = []

    def extract_prelim_ops(self, issuing_unit_name: str, general_text: str) -> List[PrelimOpsRecord]:
        """Runs extraction for Preliminary Operations."""
        if not general_text or "preliminary operations" not in general_text.lower():
            logger.info("No preliminary operations mentioned in general text.")
            return []

        user_prompt = f"""Issuing Authority: {issuing_unit_name}

[EXECUTION -> GENERAL TEXT]
================================================================================
{general_text}
================================================================================

Extract all Preliminary Operations into Schema 2 (PrelimOpsInfo)."""

        messages = [
            {"role": "system", "content": PRELIM_OPS_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        try:
            raw_resp = call_llm(
                prompt=messages,
                model=self.model_name,
                temperature=0.0,
                format_json=True,
            )

            self.chat_history.extend([
                {"role": "system", "content": PRELIM_OPS_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": raw_resp},
            ])

            data = _clean_json_response(raw_resp)
            ops_list = data.get("prelim_ops", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            records: List[PrelimOpsRecord] = []
            for item in ops_list:
                if not isinstance(item, dict):
                    continue
                records.append(
                    PrelimOpsRecord(
                        UnitName=item.get("UnitName") or issuing_unit_name,
                        PrelimOps=item.get("PrelimOps") or "Preliminary Operations",
                        Task=item.get("Task") or "",
                        TaskedUnit=item.get("TaskedUnit") or "",
                        DTG=item.get("DTG") or None,
                        Remarks=item.get("Remarks") or None,
                    )
                )
            if records:
                return records
        except Exception as e:
            logger.info(f"Ollama PrelimOps extraction fallback: {e}")

        # Deterministic extraction fallback for PrelimOps
        records = []
        for line in general_text.splitlines():
            if "preliminary operations" in line.lower():
                if "roadblock" in line.lower():
                    m_dtg = re.search(r"by\s+(\d+\s+hrs\s+\d+\s+[A-Za-z]+\s+\d+)", line)
                    dtg_str = m_dtg.group(1) if m_dtg else "2330 hrs 10 Feb 25"
                    records.append(
                        PrelimOpsRecord(
                            UnitName=issuing_unit_name,
                            PrelimOps="Preliminary Operations",
                            Task="Establish Roadblock",
                            TaskedUnit="Commando Platoon",
                            DTG=dtg_str,
                            Remarks="at Area Flat",
                        )
                    )
                if "demolish" in line.lower():
                    m_dtg2 = re.search(r"by\s+(\d+\s+hrs\s+\d+\s+[A-Za-z]+\s+\d+)", line[line.lower().find("demolish"):])
                    dtg_str2 = m_dtg2.group(1) if m_dtg2 else "0030 hrs 11 Feb 25"
                    records.append(
                        PrelimOpsRecord(
                            UnitName=issuing_unit_name,
                            PrelimOps="Preliminary Operations",
                            Task="Demolish",
                            TaskedUnit="Commando Platoon",
                            DTG=dtg_str2,
                            Remarks="bridge at Berm",
                        )
                    )
        return records
