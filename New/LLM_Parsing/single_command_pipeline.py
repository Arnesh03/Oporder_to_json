"""
app/single_command_pipeline.py
------------------------------
Defines the single command extraction pipeline utilizing local Ollama exclusively.
No external API calls are made. All missing fields default to -1 for integers or "Not Available" for strings.
Extracted keys match the casing/spaces of the military tasking table.
"""

from __future__ import annotations
import os
import json
import urllib.request
from pathlib import Path
from typing import Any, Tuple, List, Optional, Dict
from pydantic import BaseModel, Field

try:
    from .config import ROOT_DIR, SINGLE_COMMANDS_SCHEMA_DIR
    from .llm_client import llm_classify_command, call_llm as _client_call_llm
    from .utils import parse_llm_json
except ImportError:
    from LLM_Parsing.config import ROOT_DIR, SINGLE_COMMANDS_SCHEMA_DIR
    from LLM_Parsing.llm_client import llm_classify_command, call_llm as _client_call_llm
    from LLM_Parsing.utils import parse_llm_json


# 1. Pydantic Schema definitions (Internal schema.py content merged)
class OrderRecord(BaseModel):
    phaseno: Optional[str] = Field("Not Available", alias="Phaseno", description="Phase number, e.g. '1', '2'")
    unit_name: Optional[str] = Field("Not Available", alias="UnitName", description="Executing unit name, e.g. 'A Company'")
    task: Optional[str] = Field("Not Available", alias="Task", description="Assigned tactical task, e.g. 'Capture', 'Breach', 'Firebase', 'Move'")
    related_to: Optional[str] = Field("Not Available", alias="RelatedTo", description="Supported/friendly unit in purpose clause, e.g. 'D Company'")
    related_to_purpose: Optional[str] = Field("Not Available", alias="RelatedToPuropse", description="Purpose task or action provided to related unit, e.g. 'Provide Firebase', 'Attack'")
    related_from: Optional[str] = Field("Not Available", alias="Related from", description="Source/parent formation, e.g. '12 Infantry Battalion'")
    objective: Optional[str] = Field("Not Available", alias="Objective", description="Named objective or grid, e.g. 'Kigali North'")
    timing_type: Optional[str] = Field("Not Available", alias="TimingType", description="Timing qualifier word, e.g. 'DTG', 'NLT', 'NET', 'on-order'")
    dtg: Optional[str] = Field("Not Available", alias="DTG", description="Literal DateTime Group or time, e.g. '110100Z FEB 25'")
    success_signal: Optional[str] = Field("Not Available", alias="Success Signal", description="Codeword or pyrotechnic signal, e.g. 'green star flare'")
    formation: Optional[str] = Field("Not Available", alias="Formation", description="Tactical formation, e.g. 'two-front', 'column', 'single file'")
    start_loc: Optional[str] = Field("Not Available", alias="StartLoc", description="Start location or FUP, e.g. 'FUP Alpha'")
    remarks: Optional[str] = Field("Not Available", alias="Remarks", description="Catch-all for constraints or instructions, e.g. 'maintain radio silence'")

    model_config = {
        "populate_by_name": True,
        "extra": "ignore"
    }


SCHEMA_FIELDS = [
    "phaseno",
    "unit_name",
    "task",
    "related_to",
    "related_to_purpose",
    "related_from",
    "objective",
    "timing_type",
    "dtg",
    "success_signal",
    "formation",
    "start_loc",
    "remarks",
]

ALIASED_FIELDS = [
    "Phaseno",
    "UnitName",
    "Task",
    "RelatedTo",
    "RelatedToPuropse",
    "RelatedToPurpose",
    "Related from",
    "Objective",
    "TimingType",
    "DTG",
    "Success Signal",
    "Formation",
    "StartLoc",
    "Remarks",
]


def _map_alias_to_field(field_name: str) -> str:
    alias_map = {
        "Phaseno": "phaseno",
        "UnitName": "unit_name",
        "Task": "task",
        "RelatedTo": "related_to",
        "RelatedToPuropse": "related_to_purpose",
        "RelatedToPurpose": "related_to_purpose",
        "Related from": "related_from",
        "Objective": "objective",
        "TimingType": "timing_type",
        "DTG": "dtg",
        "Success Signal": "success_signal",
        "Formation": "formation",
        "StartLoc": "start_loc",
        "Remarks": "remarks",
    }
    return alias_map.get(field_name, field_name)


# 2. Doctrinal Reference Blocks (Internal doctrine_kb.py content merged)
DOCTRINE_BLOCK = """
DOCTRINAL REFERENCE:

Offensive tasks: movement to contact, attack, exploitation, pursuit, capture.
Defensive tasks: area defense, mobile defense, retrograde.
Other common tasks: reconnaissance, screen, guard, cover, withdraw, report, move, in reserve, provide firebase.

Forms of maneuver: envelopment, flank attack, frontal attack, infiltration, penetration, turning movement.

Purpose verbs: fix, block, disrupt, delay, destroy, clear, secure, seize, support.

Formations: column, line, wedge, vee, echelon, staggered column, 1 front, 2 front.

Timing types: NLT (no later than), NET (not earlier than), on order, immediate, DTG (date time group), NB (not before).
""".strip()


# 3. DB & Connection utilities (Delegated to unified app.db layer)
try:
    from .db import save_single_command as _save_single_command_to_db
except ImportError:
    from LLM_Parsing.db import save_single_command as _save_single_command_to_db


def _get_schema_text(bucket_type: str) -> str:
    bucket_name = bucket_type.lower().replace("-", "_")
    schema_path = SINGLE_COMMANDS_SCHEMA_DIR / f"{bucket_name}_schema.json"
    
    if schema_path.exists():
        return schema_path.read_text(encoding="utf-8")
    return '{"type": "object", "properties": {"info": {"type": "string"}}}'


def _get_constraints_text(bucket_type: str) -> str:
    bucket_name = bucket_type.lower().replace("-", "_")
    constraints_path = SINGLE_COMMANDS_SCHEMA_DIR / f"{bucket_name}_constraints.md"
    
    if constraints_path.exists():
        return constraints_path.read_text(encoding="utf-8")
    return ""


def _parse_schema_fields_and_descriptions(schema_text: str) -> Tuple[List[str], str]:
    try:
        schema = json.loads(schema_text)
        properties = schema.get("properties", {})
        fields = list(properties.keys())
        
        desc_lines = ["TARGET SCHEMA (fill only these fields using the exact names, leave a field null if not stated):"]
        for field, details in properties.items():
            desc = details.get("description", "")
            desc_lines.append(f"- {field}: {desc}")
            
        desc_lines.append("\nRULES:")
        desc_lines.append("- Only use words that actually appear in, or are direct synonyms of, the source text.")
        desc_lines.append("- Never invent a value. If a field is not stated, leave it null.")
        
        return fields, "\n".join(desc_lines)
    except Exception:
        return ["unit", "action", "to"], "TARGET SCHEMA"


# 4. Ollama Call utility
def call_llm(system: str, user: str, response_format: Optional[Any] = "json") -> str:
    """Sends chat prompt exclusively to local Ollama instance."""
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user}
    ]

    def _post_json(url: str, payload: Dict[str, Any], timeout: int = 120) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "llama3.2")
    url = host + "/api/chat"
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
            "temperature": float(os.getenv("LLM_TEMPERATURE", "0.0")),
            "num_predict": int(os.getenv("LLM_NUM_PREDICT", "8192")),
            "num_ctx": int(os.getenv("LLM_NUM_CTX", "32768")),
        },
    }
    if response_format:
        payload["format"] = response_format

    try:
        out = _post_json(url, payload)
        return (out.get("message", {}) or {}).get("content", "") or ""
    except Exception as e:
        if "404" in str(e):
            try:
                fallback_model = model.split(":")[0] if ":" in model else "llama3.2"
                payload["model"] = fallback_model
                out = _post_json(url, payload)
                return (out.get("message", {}) or {}).get("content", "") or ""
            except Exception:
                pass
        raise RuntimeError(
            f"Failed to communicate with Ollama at {url}: {e}. "
            f"Please ensure Ollama is running (`ollama serve`) and the model '{model}' is installed (`ollama pull {model}`)."
        ) from e


def _strip_json_fences(text: str) -> str:
    return text.replace("```json", "").replace("```", "").strip()


def run_single_command_pipeline(command_text: str) -> Tuple[str, dict]:
    """
    Runs the multi-stage generic pipeline for a single command using Ollama.
    """
    # Step 1: Classify command
    bucket_type = llm_classify_command(command_text)
    
    # Step 2: Load constraints (if present for this task type)
    schema_text = ""
    constraints_text = _get_constraints_text(bucket_type)
    
    # Step 3: Statically target the 13 columns as the extraction schema
    fields = ALIASED_FIELDS
    aliased_schema_fields = ALIASED_FIELDS
    
    # Generate schema description prompt based on target table columns
    desc_lines = ["TARGET SCHEMA (fill these exact fields based on source text, omit or leave Not Available if unstated):"]
    desc_lines.append("- Phaseno: Operational Phase number (e.g. '1', '2', 'Phase 1', 'Phase 0')")
    desc_lines.append("- UnitName: The executing tactical unit assigned the primary task (e.g. 'A Company', '11 Infantry Battalion', 'Bravo Company')")
    desc_lines.append("- Task: The assigned tactical mission task (e.g. 'Capture', 'Breach', 'Attack', 'Firebase', 'Defend', 'Occupy', 'Block', 'Destroy', 'In Reserve')")
    desc_lines.append("- Related from: The parent formation / source brigade or battalion the unit originates or was detached from (e.g. '12 Infantry Battalion', '52 Infantry Brigade')")
    desc_lines.append("- RelatedTo: The friendly/supported unit or adjacent element enabled in the purpose clause (e.g. 'D Company', '13 Infantry Battalion', 'Bravo Company'). Not the executing unit.")
    desc_lines.append("- RelatedToPuropse: The purpose action or support provided to the related unit (e.g. 'Provide Firebase', 'Attack', 'Assist in deployment', 'Breakout').")
    desc_lines.append("- Objective: The primary terrain objective, obstacle, or grid coordinate (e.g. 'Kigali North', 'Paris', 'Mahe Plains', 'Ulm')")
    desc_lines.append("- TimingType: The timing constraint qualifier word (e.g. 'DTG', 'NLT', 'NET', 'on-order', 'NB')")
    desc_lines.append("- DTG: The exact DateTime Group or timestamp string (e.g. '110100Z FEB 25', '110300Z FEB 25', '121200Z FEB 25')")
    desc_lines.append("- Success Signal: Pyrotechnic or codeword reporting success (e.g. 'green star flare', 'codeword VICTOR', 'amber flare', 'two green smoke')")
    desc_lines.append("- Formation: The tactical movement formation (e.g. 'two-front', 'two-front formation', 'column', 'single file', 'line')")
    desc_lines.append("- StartLoc: Starting location, Assembly Area, ORP, or FUP (e.g. 'FUP Alpha', 'Assembly Area Lion', 'FUP Delta', 'ORP Falcon')")
    desc_lines.append("- Remarks: Catch-all for tactical instructions, constraints, or ROE (e.g. 'maintain radio silence', 'secure dry canal bed', 'screen western avenues')")
    schema_description = "\n".join(desc_lines)

    context_block = f"{DOCTRINE_BLOCK}\n\n{schema_description}"
    if constraints_text:
        context_block += f"\n\nCONSTRAINTS:\n{constraints_text}"
        
    # Step 4: Stage A - Entity Identification & Slot Mapping
    stage_a_system = """You are an expert military order parser. You identify verbatim spans of text in a command and map each one to a schema field.
Respond ONLY with a JSON object containing a 'candidates' list, no preamble, no markdown fences.
Each element: {"field": <schema field name>, "span_text": <exact verbatim substring>}.
Only use field names from this list: """ + ", ".join(aliased_schema_fields) + """
If nothing in the text maps to a field, omit it - do not guess.

FEW-SHOT EXAMPLES:

Example 1:
Source: "In Phase 1, A Company from 12 Infantry Battalion will move from FUP Alpha in two-front formation to Capture Kigali North by DTG 110100Z FEB 25 to provide a firebase for D Company's attack, signaling success with green star flare; remarks, maintain radio silence."
Output:
{
  "candidates": [
    {"field": "Phaseno", "span_text": "Phase 1"},
    {"field": "UnitName", "span_text": "A Company"},
    {"field": "Related from", "span_text": "12 Infantry Battalion"},
    {"field": "StartLoc", "span_text": "FUP Alpha"},
    {"field": "Formation", "span_text": "two-front formation"},
    {"field": "Task", "span_text": "Capture"},
    {"field": "Objective", "span_text": "Kigali North"},
    {"field": "TimingType", "span_text": "DTG"},
    {"field": "DTG", "span_text": "110100Z FEB 25"},
    {"field": "RelatedToPuropse", "span_text": "provide a firebase"},
    {"field": "RelatedTo", "span_text": "D Company"},
    {"field": "Success Signal", "span_text": "green star flare"},
    {"field": "Remarks", "span_text": "maintain radio silence"}
  ]
}

Example 2:
Source: "In Phase 1, 11 Infantry Battalion ex 52 Infantry Brigade will step off from FUP Delta in column formation to Breach the obstacle belt at Paris by DTG 110300Z FEB 25 to assist 13 Infantry Battalion in deployment, sending codeword VICTOR upon breach; remarks, secure dry canal bed."
Output:
{
  "candidates": [
    {"field": "Phaseno", "span_text": "Phase 1"},
    {"field": "UnitName", "span_text": "11 Infantry Battalion"},
    {"field": "Related from", "span_text": "52 Infantry Brigade"},
    {"field": "StartLoc", "span_text": "FUP Delta"},
    {"field": "Formation", "span_text": "column formation"},
    {"field": "Task", "span_text": "Breach"},
    {"field": "Objective", "span_text": "obstacle belt at Paris"},
    {"field": "TimingType", "span_text": "DTG"},
    {"field": "DTG", "span_text": "110300Z FEB 25"},
    {"field": "RelatedToPuropse", "span_text": "assist in deployment"},
    {"field": "RelatedTo", "span_text": "13 Infantry Battalion"},
    {"field": "Success Signal", "span_text": "codeword VICTOR"},
    {"field": "Remarks", "span_text": "secure dry canal bed"}
  ]
}"""

    user_prompt_a = f"{context_block}\n\nSOURCE TEXT:\n{command_text}"
    # Stage A call
    raw_a = call_llm(stage_a_system, user_prompt_a, response_format="json")
    
    try:
        obj_a = parse_llm_json(raw_a)
        candidates = obj_a.get("candidates", []) if isinstance(obj_a, dict) else []
    except Exception as e:
        print(f"Warning: Stage A parsing failed: {e}. Raw: {raw_a}")
        candidates = []
        
    # Step 5: Stage B - Grounded Value Filling
    stage_b_system = """You are an expert military order parser. You are given a list of candidate (field, span_text) extracted from the command.
For each, produce the literal field value as it should appear in the final record - normalized (e.g. spelled-out numbers -> digits) but never invented beyond what the span/source text supports.
- Map timing qualifiers ('DTG', 'NLT', 'NET', 'on-order') to 'TimingType'.
- Map literal timestamps ('110100Z FEB 25') to 'DTG'.
- Map supported units in purpose clauses ('D Company') to 'RelatedTo'.
- Map purpose actions ('Provide Firebase', 'Assist in deployment') to 'RelatedToPuropse'.
- Map parent units ('12 Infantry Battalion') to 'Related from'.
- If a field is not present in the command, output 'Not Available'.
Respond ONLY with a JSON object conforming to the target schema."""

    user_prompt_b = (
        f"{context_block}\n\nSOURCE TEXT:\n{command_text}\n\n"
        f"CANDIDATES:\n{json.dumps(candidates, indent=2)}"
    )
    
    # Apply strict JSON schema token constraints (GBNF) for Stage B
    schema_constraint = OrderRecord.model_json_schema()
    raw_b = call_llm(stage_b_system, user_prompt_b, response_format=schema_constraint)
    
    try:
        extracted_data = parse_llm_json(raw_b)
        is_valid = True
    except Exception as e:
        print(f"Warning: Stage B parsing failed: {e}. Raw: {raw_b}")
        extracted_data = {"raw_output": raw_b}
        is_valid = False

    # Construct Pydantic record using canonical field names
    record_data = {}
    for k, val in extracted_data.items():
        field_name = _map_alias_to_field(k)
        if field_name in SCHEMA_FIELDS:
            record_data[field_name] = str(val) if val is not None else "Not Available"

    record = OrderRecord(**record_data)

    # Ensure NA defaults are set for unmentioned fields
    for alias_name in ALIASED_FIELDS:
        if alias_name == "RelatedToPurpose":
            continue
        field_name = _map_alias_to_field(alias_name)
        val = getattr(record, field_name, None)
        if val is None or val == "" or val == "Not Available":
            setattr(record, field_name, "Not Available")

    # Harmonize bucket with primary extracted tactical task if applicable
    if record.task and record.task != "Not Available" and bucket_type.lower() in ["move", "additional-set", "defend"]:
        bucket_type = record.task.capitalize()

    # Serialize back using exact casing and space aliases
    final_dict = record.model_dump(by_alias=True)

    # Step 6: Save run to Database
    try:
        _save_single_command_to_db(command_text, bucket_type, final_dict, is_valid)
    except Exception as e:
        print(f"Warning: Failed to save to DB: {e}")
         
    return bucket_type, final_dict


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        text = " ".join(sys.argv[1:])
    else:
        text = "In Phase 1, A Company from 12 Infantry Battalion will move from FUP Alpha in two-front formation to Capture Kigali North by DTG 110100Z FEB 25 to provide a firebase for D Company's attack, signaling success with green star flare; remarks, maintain radio silence."

    print(f"\n--- Input Command ---\n{text}\n")
    bucket, output = run_single_command_pipeline(text)
    print(f"--- Classified Bucket: {bucket} ---")
    print("--- Extracted JSON Output ---")
    print(json.dumps(output, indent=2))
