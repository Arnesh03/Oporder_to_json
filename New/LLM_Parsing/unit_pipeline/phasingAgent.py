"""
LLM_Parsing.unit_pipeline.phasingAgent
--------------------------------------
Dedicated Agent for extracting Schema 3: Phase Info from EXECUTION -> General.

Schema 3: Phase Info:
- UnitName: String (Issuing unit authority, e.g. "12 Inf Bn")
- PhNumer: Integer (Phase Number, e.g. 1, 2)
- Task: String (Phase summary / tasks, e.g. "A and B companies will capture North and East")
"""

from __future__ import annotations
import json
import logging
import os
import re
from typing import List, Dict, Any, Optional
from ..llm_client import call_llm
from .registry_creator import PhaseInfoRecord

logger = logging.getLogger("PhasingAgent")

PHASING_SYSTEM_PROMPT = """You are an expert military tactical parsing agent specialized in Operational Phase Breakdown (Schema 3: Phase Info).

Your task is to extract all overarching phase assignments from the provided EXECUTION -> General text into strict JSON format.

Output a JSON object with key "phases" containing a list of records.
Each record MUST contain the following exact fields:
- "UnitName": (string, the issuing unit authority, e.g. "12 Inf Bn", "52 Inf Bde", "7 Inf Div")
- "PhNumer": (integer or null, phase number e.g. 1, 2, or null for general reserve/support mandates)
- "Task": (string, concise summary of the overarching operational mission for this phase)

CRITICAL RULES:
1. Extract Phase 1, Phase 2, Phase 3, and any overarching Reserve / Support mandate across phases.
2. DO NOT hallucinate subordinate unit tasks not mentioned in the General text.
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


class PhasingAgent:
    """Dedicated LLM Agent extracting Schema 3: Phase Info."""

    def __init__(self, model_name: Optional[str] = None):
        self.model_name = model_name or os.getenv("OLLAMA_MODEL", "llama3.2")
        self.chat_history: List[Dict[str, str]] = []

    def extract_phase_info(self, issuing_unit_name: str, general_text: str) -> List[PhaseInfoRecord]:
        """Runs extraction for Phase Info."""
        if not general_text:
            logger.info("No general text provided for PhasingAgent.")
            return []

        user_prompt = f"""Issuing Authority: {issuing_unit_name}

[EXECUTION -> GENERAL TEXT]
================================================================================
{general_text}
================================================================================

Extract all overarching phase assignments into Schema 3 (Phase Info)."""

        messages = [
            {"role": "system", "content": PHASING_SYSTEM_PROMPT},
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
                {"role": "system", "content": PHASING_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
                {"role": "assistant", "content": raw_resp},
            ])

            data = _clean_json_response(raw_resp)
            phase_list = data.get("phases", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            records: List[PhaseInfoRecord] = []
            for item in phase_list:
                if not isinstance(item, dict):
                    continue
                p_num = item.get("PhNumer")
                if p_num is not None:
                    digits = re.findall(r"\d+", str(p_num))
                    p_num = int(digits[0]) if digits else None
                records.append(
                    PhaseInfoRecord(
                        UnitName=item.get("UnitName") or issuing_unit_name,
                        PhNumer=p_num,
                        Task=item.get("Task") or "",
                    )
                )
            if records:
                return records
        except Exception as e:
            logger.info(f"Ollama PhasingAgent extraction fallback: {e}")

        # Deterministic extraction fallback for Phase Info
        records = []
        for line in general_text.splitlines():
            l_strip = line.strip()
            if not l_strip or "preliminary operations" in l_strip.lower() or "operations will be conducted" in l_strip.lower():
                continue
            
            p_match = re.search(r"Phase\s*(\d+)", l_strip, re.IGNORECASE)
            if p_match:
                p_num = int(p_match.group(1))
                task_txt = re.sub(r"^Phase\s*\d+[\.\s\:]*", "", l_strip).strip()
                records.append(
                    PhaseInfoRecord(
                        UnitName=issuing_unit_name,
                        PhNumer=p_num,
                        Task=task_txt,
                    )
                )
            elif "reserve" in l_strip.lower() or "support" in l_strip.lower():
                records.append(
                    PhaseInfoRecord(
                        UnitName=issuing_unit_name,
                        PhNumer=None,
                        Task=l_strip,
                    )
                )
        return records
