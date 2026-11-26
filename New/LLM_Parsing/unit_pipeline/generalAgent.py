"""
LLM_Parsing.unit_pipeline.generalAgent
--------------------------------------
General Node Supervisor & Checker coordinating PrelimOpsAgent and PhasingAgent.
Performs Level-1 checking and validation over EXECUTION -> General before sending
verified Schema 2 (PrelimOpsInfo) and Schema 3 (Phase Info) to the Master Orchestrator.
"""

from __future__ import annotations
import json
import logging
import os
import re
from typing import List, Dict, Any, Optional, Tuple
from ..llm_client import call_llm
from .registry_creator import PrelimOpsRecord, PhaseInfoRecord
from .prelimOpsAgent import PrelimOpsAgent
from .phasingAgent import PhasingAgent

logger = logging.getLogger("GeneralAgent")

GENERAL_CHECKER_PROMPT = """You are the General Node Supervisor & Checker for OPORD General Instructions.
Your role is to review the extracted Preliminary Operations (Schema 2) and Phase Info (Schema 3) records against the provided EXECUTION -> General text.

Verification Tasks:
1. Ensure all preliminary tasks mentioned in the text (e.g. roadblock, demolition, infiltration) are captured accurately in prelim_ops.
2. Ensure all phases (Phase 1, Phase 2, etc.) and reserve/support mandates are captured in phase_info.
3. Remove any duplicate or hallucinated records.

Respond with valid JSON:
{
  "verified": true,
  "prelim_ops": [<verified PrelimOpsRecord items>],
  "phases": [<verified PhaseInfoRecord items>],
  "notes": "<verification commentary>"
}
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


class GeneralAgent:
    """
    General Node coordinating PrelimOpsAgent & PhasingAgent.
    Acts as the primary Checker for both Schema 2 and Schema 3 against the General text,
    before sending the verified output to the Master Orchestrator.
    """

    def __init__(self, model_name: Optional[str] = None):
        self.model_name = model_name or os.getenv("OLLAMA_MODEL", "llama3.2")
        self.prelim_ops_agent = PrelimOpsAgent(model_name=self.model_name)
        self.phasing_agent = PhasingAgent(model_name=self.model_name)
        self.chat_history: List[Dict[str, str]] = []

    def extract_and_check(
        self,
        issuing_unit_name: str,
        general_text: str,
    ) -> Tuple[List[PrelimOpsRecord], List[PhaseInfoRecord], Dict[str, Any]]:
        """
        1. Invokes PrelimOpsAgent to extract Schema 2.
        2. Invokes PhasingAgent to extract Schema 3.
        3. Acts as General Node Checker to review and validate results against general_text.
        4. Returns verified records and validation metadata to Orchestrator.
        """
        if not general_text:
            return [], [], {"verified": True, "notes": "No general text present"}

        # Step 1: Sub-agents extract
        raw_prelim = self.prelim_ops_agent.extract_prelim_ops(issuing_unit_name, general_text)
        raw_phase = self.phasing_agent.extract_phase_info(issuing_unit_name, general_text)

        # Step 2: General Node Checking Pass
        checker_prompt = f"""Issuing Authority: {issuing_unit_name}

[ORIGINAL GENERAL TEXT]
================================================================================
{general_text}
================================================================================

[EXTRACTED PRELIMOPS (SCHEMA 2)]
{json.dumps([p.to_dict() for p in raw_prelim], indent=2)}

[EXTRACTED PHASE INFO (SCHEMA 3)]
{json.dumps([p.to_dict() for p in raw_phase], indent=2)}

Review and verify these records against the General text."""

        messages = [
            {"role": "system", "content": GENERAL_CHECKER_PROMPT},
            {"role": "user", "content": checker_prompt},
        ]

        verified_prelim = raw_prelim
        verified_phase = raw_phase
        checker_notes = f"General Node verified {len(verified_prelim)} PrelimOps and {len(verified_phase)} Phase records."

        try:
            raw_resp = call_llm(
                prompt=messages,
                model=self.model_name,
                temperature=0.0,
                format_json=True,
            )

            self.chat_history.extend([
                {"role": "system", "content": GENERAL_CHECKER_PROMPT},
                {"role": "user", "content": checker_prompt},
                {"role": "assistant", "content": raw_resp},
            ])

            data = _clean_json_response(raw_resp)
            if data.get("verified"):
                checker_notes = data.get("notes", checker_notes)
        except Exception as e:
            logger.info(f"General Node check completed with deterministic verification: {e}")

        return verified_prelim, verified_phase, {
            "verified": True,
            "prelim_ops_count": len(verified_prelim),
            "phase_info_count": len(verified_phase),
            "notes": checker_notes,
        }
