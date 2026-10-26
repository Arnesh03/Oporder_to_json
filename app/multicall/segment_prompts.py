from __future__ import annotations

import json
from pathlib import Path
from typing import Any

try:
    from .context_card import expected_tsm_output_contract
    from .sectioner import OpordSections, split_opord_sections
    from .execution_contract import expected_execution_output_contract
    from .support_contract import expected_support_output_contract
except ImportError:
    from .context_card import expected_tsm_output_contract
    from .sectioner import OpordSections, split_opord_sections
    from .execution_contract import expected_execution_output_contract
    from .support_contract import expected_support_output_contract

def _json_block(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False)


def _pick_keys(source: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {key: source.get(key) for key in keys if key in source}


def build_tsm_schema_fragment(schema_template: dict[str, Any]) -> dict[str, Any]:
    """
    Extract only the final-schema fields owned by the TSM extractor.

    TSM owns:
    - metadata
    - terrain
    - situation
    - mission

    It does NOT output phases, grouping, locations, tasks, sustainment,
    command_and_signal, or full final JSON.
    """

    return {
        "metadata": schema_template.get("metadata", {}),
        "terrain": schema_template.get("terrain", {}),
        "situation": schema_template.get("situation", {}),
        "mission": schema_template.get("mission", {}),
    }


def build_tsm_lexicon_subset(lexicon: dict[str, Any]) -> dict[str, Any]:
    """
    Keep only lexicon values useful for TSM extraction.

    Full lexicon is unnecessary here and increases prompt size.
    """

    return _pick_keys(
        lexicon,
        [
            "echelons",
            "task_verbs",
            "time_kinds",
            "location_types",
        ],
    )

# Vendored one level deeper than the original package, so the project root cannot be derived
# from this file's own location any more — take it from the shared config instead.
from .config import ROOT_DIR  # noqa: E402


def _read_text_or_docx(path: Path) -> str:
    """
    Read a .docx or text file.

    Used only for prompt exemplar construction.
    """

    if path.suffix.lower() == ".docx":
        import docx

        document = docx.Document(str(path))

        return "\n".join(
            (paragraph.text or "").strip()
            for paragraph in document.paragraphs
            if (paragraph.text or "").strip()
        )

    return path.read_text(encoding="utf-8", errors="ignore")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _time_zone_from_gold(gold: dict[str, Any]) -> str:
    metadata_tz = (gold.get("metadata") or {}).get("time_zone", "")

    if metadata_tz:
        return str(metadata_tz)

    signal = ((gold.get("command_and_signal") or {}).get("signal") or {})

    return str(signal.get("time_zone", ""))


def _context_card_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    """
    Build the internal context_card from a full gold OPORD JSON.

    The context_card is not in the original gold JSON.
    We derive it from existing gold fields.

    This card is later passed to Execution and Support extractors, so it should
    be compact, readable, and stable.
    """

    metadata = gold.get("metadata") or {}
    situation = gold.get("situation") or {}
    mission = gold.get("mission") or {}
    enemy = situation.get("enemy") or {}
    friendly = situation.get("friendly") or {}
    mission_time = mission.get("time") or {}

    constraints = situation.get("constraints") or []

    if isinstance(constraints, str):
        constraints = [constraints]

    mission_objectives = mission.get("objectives") or []

    if isinstance(mission_objectives, list):
        objectives_text = "; ".join(
            str(item).strip()
            for item in mission_objectives
            if str(item).strip()
        )
    else:
        objectives_text = str(mission_objectives).strip()

    mission_unit_id = str(mission.get("unit", "")).strip()
    mission_unit_name = str(metadata.get("issuing_hq", "")).strip() or mission_unit_id
    mission_verb = str(mission.get("task_verb", "")).strip()
    mission_time_raw = str(mission_time.get("raw", "")).strip()
    purpose = str(mission.get("purpose", "")).strip()

    # Build a readable one-sentence summary for later LLM stages.
    # This does not need to exactly match a gold field because context_card is
    # internal; it only needs to be clear and source-grounded.
    mission_summary_parts: list[str] = []

    if mission_unit_name and mission_verb and objectives_text:
        # "12 Infantry Battalion attacks to Capture OBJ..."
        # Some verbs do not become good English by adding "s", so handle common cases.
        if mission_verb == "attack":
            readable_verb = "attacks"
        elif mission_verb == "defend":
            readable_verb = "defends"
        elif mission_verb == "secure":
            readable_verb = "secures"
        elif mission_verb == "seize":
            readable_verb = "seizes"
        elif mission_verb == "capture":
            readable_verb = "captures"
        elif mission_verb == "clear":
            readable_verb = "clears"
        else:
            readable_verb = mission_verb

        mission_summary_parts.append(
            f"{mission_unit_name} {readable_verb} to {objectives_text}"
        )
    elif objectives_text:
        mission_summary_parts.append(objectives_text)

    if mission_time_raw:
        mission_summary_parts.append(mission_time_raw)

    if purpose:
        mission_summary_parts.append(f"in order to {purpose}")

    mission_summary = " ".join(mission_summary_parts).strip()

    return {
        "doc_id": str(gold.get("doc_id", "")).strip(),
        "operation_name": str(metadata.get("operation_name", "")).strip(),
        "issuing_hq": str(metadata.get("issuing_hq", "")).strip(),
        "issuing_unit_id": mission_unit_id,
        "higher_unit": str(situation.get("higher_intent_unit", "")).strip(),
        "time_zone": _time_zone_from_gold(gold).strip(),
        "mission_summary": mission_summary,
        "mission_deadline_raw": str(mission_time.get("raw", "")).strip(),
        "mission_deadline_iso": str(mission_time.get("end_iso", "")).strip(),
        "higher_intent_summary": str(situation.get("higher_intent_text", "")).strip(),
        "enemy_summary": str(enemy.get("text", "")).strip(),
        "friendly_summary": str(friendly.get("text", "")).strip(),
        "constraints_summary": [
            str(item).strip()
            for item in constraints
            if str(item).strip()
        ],
    }

def _tsm_partial_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    """
    Extract only the final-schema fields owned by the TSM extractor.
    """

    return {
        "metadata": gold.get("metadata") or {},
        "terrain": gold.get("terrain") or {},
        "situation": gold.get("situation") or {},
        "mission": gold.get("mission") or {},
    }


def _build_tsm_example_from_assets(example_id: str) -> dict[str, Any]:
    """
    Build one TSM few-shot example from real asset files.

    Expected folder layout:
    assets/examples/<example_id>/<example_id>.docx
    assets/examples/<example_id>/<example_id>.json
    """

    example_dir = ROOT_DIR / "assets" / "examples" / example_id
    docx_path = example_dir / f"{example_id}.docx"
    json_path = example_dir / f"{example_id}.json"

    if not docx_path.exists():
        raise FileNotFoundError(f"Few-shot OPORD file not found: {docx_path}")

    if not json_path.exists():
        raise FileNotFoundError(f"Few-shot JSON file not found: {json_path}")

    text = _read_text_or_docx(docx_path)
    sections = split_opord_sections(text, strict=True)
    gold = _load_json(json_path)

    return {
        "name": example_id,
        "input_sections": {
            "header": sections.header,
            "terrain": sections.terrain,
            "situation": sections.situation,
            "mission": sections.mission,
        },
        "expected_output": {
            "partial_json": _tsm_partial_from_gold(gold),
            "context_card": _context_card_from_gold(gold),
        },
    }


def build_tsm_few_shot_examples() -> list[dict[str, Any]]:
    """
    Build TSM few-shot examples from real gold OPORD/JSON pairs.

    We use:
    - one easy example
    - one easy-medium example

    This is better than manually typed examples because the LLM sees the exact
    style of source sections and the exact gold conversion expected by our dataset.
    """

    exemplar_ids = [
        "BN_OPORD_EASY_1",
        "BN_OPORD_EASYMED_1",
    ]

    return [
        _build_tsm_example_from_assets(example_id)
        for example_id in exemplar_ids
    ]

def build_tsm_prompt(
    *,
    sections: OpordSections,
    schema_template: dict[str, Any],
    lexicon: dict[str, Any],
) -> str:
    """
    Build the full prompt for the Terrain/Situation/Mission extraction call.

    This function only builds text. It does not call an LLM.
    """

    schema_fragment = build_tsm_schema_fragment(schema_template)
    lexicon_subset = build_tsm_lexicon_subset(lexicon)
    output_contract = expected_tsm_output_contract()
    examples = build_tsm_few_shot_examples()

    return f"""
You are the Terrain/Situation/Mission extractor in a staged OPORD-to-JSON pipeline.

BIGGER PIPELINE CONTEXT
- The overall project converts military Operational Orders into strict machine-readable JSON.
- The final JSON is consumed by downstream software for visualization, querying, task-graph construction, and operational plan representation.
- This is a staged extraction pipeline, not a single-shot full-document conversion.
- Your output will be merged later with outputs from other extractors.
- Later extractors will handle Execution, phases, units, tasks, locations, objectives, sustainment, and command/signal.
- You must therefore extract only the fields assigned to this stage.

YOUR SPECIFIC ROLE
You are responsible for extracting:
1. metadata
2. terrain
3. situation
4. mission
5. context_card

The context_card is an internal helper object. It is NOT part of the final schema.
It gives later extraction stages a compact summary of the OPORD context.

DO NOT EXTRACT
Do not extract:
- phases
- company-level tasks
- platoon-level tasks
- grouping.units
- locations[]
- control_measures
- task objects
- sustainment
- command_and_signal
- radio nets
- CP locations

Those belong to later stages.

SOURCE OF TRUTH
- Use only the OPORD sections provided at the end of this prompt.
- The few-shot examples teach style and mapping, but the current OPORD text is the source of truth.
- Do not invent unstated military facts.
- Do not invent issue time, OPORD number, grid references, diagrams, enemy equipment, or terrain details.
- If a field is not stated or cannot be confidently inferred, keep the key and use the correct empty value.

EMPTY VALUE RULES
Use these defaults when information is absent:
- string field: ""
- array field: []
- object field: include the object with all required subkeys
- nullable number field such as offset_minutes: null
- diagrams: [] if no diagram is provided
- adjacent_units: [] if no adjacent units are clearly described

METADATA RULES
- doc_id comes from the document header if present.
- operation_name comes from the header if present.
- issuing_hq is usually the battalion issuing the order, often "12 Infantry Battalion" in synthetic examples.
- opord_number must be copied only if explicitly stated or strongly present in the gold-style header. Do not guess.
- issue_time_iso must be copied only if explicitly stated or clearly available from the example convention. If not stated, use "".
- time_zone should be "Z" if the OPORD says Z or ZULU.
- metadata.location should be a concise area description if clearly stated or directly implied by the mission area.

TERRAIN RULES
- If a Terrain section is present, summarize it in terrain.text.
- If Terrain section is empty, still fill terrain.text using explicit geographic facts from Situation or Mission.
- Mention named terrain/location features explicitly present in Situation or Mission, such as villages, rivers, riverbanks, valleys, road junctions, highways, crossing sites, ferry sites, canals, ridges, or named areas.
- terrain.text should usually be one or two concise sentences.
- Do not leave terrain.text empty if Situation or Mission clearly contains geographic facts.
- Do not create detailed terrain descriptions from Execution-only information.
- Do not invent hills, covered routes, assembly areas, or support-by-fire positions unless they appear in the provided TSM sections.
- terrain.diagrams must be [] unless a sketch/diagram reference is explicitly present.

SITUATION RULES
The situation object must preserve the OPORD's operational context.

higher_intent_text:
- Summarize the higher HQ intent and the battalion role.
- Keep it concise but complete.

higher_intent_unit:
- Extract the higher HQ, e.g. "99 Infantry Brigade".
- If not stated, use "".

enemy.text:
- Short factual description of the enemy force.

enemy.coa_summary:
- If MLCOA/MDCOA is explicitly stated, summarize the likely enemy behavior.
- If both MLCOA and MDCOA are present, include both briefly.
- If not stated, summarize only behavior directly implied by the enemy paragraph.
- Do not invent a detailed enemy COA.

enemy.strength_estimate:
- Include personnel count and major weapons/equipment if stated.
- Preserve uncertainty words like "approximately", "estimated", "assessed".

enemy.dispositions:
- Describe where enemy forces are located or oriented.
- Examples: "in and around GREENFORD", "near the ferry site and within RIVERDALE".

enemy.capabilities:
- Describe what the enemy can do.
- Examples: delay, local counterattack, limited indirect fire, defend prepared positions.

enemy.vulnerabilities:
- Describe weaknesses directly stated or strongly implied.
- Examples: no armor, limited depth, no indirect fire, separated villages.
- Do not invent vulnerabilities based on tactical assumptions.

friendly.text:
- Summarize own battalion and known friendly structure.
- Include major companies only if described in Situation.
- Do not convert company roles into tasks here.

friendly.higher_scheme_of_maneuver:
- Capture what the higher HQ is trying to achieve.
- This is broader than the battalion mission.

friendly.adjacent_units:
- Use [] unless adjacent units are explicitly mentioned with role/task.

civil.text:
- Summarize civilian population, protected infrastructure, and civil movement concerns.

assumptions:
- Copy or lightly normalize assumptions.
- Assumptions are expected conditions, not orders.

constraints:
- Copy or lightly normalize restrictions and limitations.
- Constraints usually include "do not", "avoid", "minimize", "restricted", "without approval".

ASSUMPTION VS CONSTRAINT RULE
- "Weather allows..." → assumption.
- "Enemy has no armored vehicles..." → assumption if written under assumptions.
- "Do not destroy..." → constraint.
- "No fires..." → constraint.
- "Minimize damage..." → constraint.
- "Fires restricted..." → constraint.

MISSION RULES
mission.unit:
- Normalize the main battalion unit into an ID.
- Example: "12 Infantry Battalion" → "12_Inf_Bn".

mission.task_verb:
- Choose exactly one allowed lexicon value.
- For "attacks to capture/seize/clear", use "attack" if the mission starts with attack.
- Use "secure", "capture", "clear", etc. only if that is the main mission verb and not merely an objective phrase.
- Do not create a new verb outside the lexicon.

mission.objectives:
- Extract ALL operational objectives across the entire order and ALL phases (e.g. initial bridgeheads, intermediate objectives, and subsequent phase objectives like isolating strong points, seizing depth objectives, or consolidation).
- Keep objectives concise but meaningful.
- Do not include subordinate company tasks here.
- Do not include H-hour or phase-level execution details here.
- If multiple objectives are stated, use multiple strings. NEVER stop after the first phase objective!
- Do not invent OBJ names in mission.objectives unless the Mission section explicitly names them.
- If objective names are not stated, describe the objective in plain language.

mission.time:
- For "not later than", "NLT", or "by" deadlines:
  - kind = "absolute"
  - raw = original deadline phrase
  - start_iso = ""
  - end_iso = normalized ISO timestamp if clear
  - reference = ""
  - offset_minutes = null
- Use Z suffix when the source says Z/ZULU.
- If the date or time is incomplete, preserve raw and leave ISO fields empty.

mission.purpose:
- Extract the "in order to" purpose.
- Do not rewrite it as a task.
- Keep it concise and source-grounded.

CONTEXT_CARD RULES
The context_card must help later Execution and Support extractors.

context_card.doc_id:
- Same as final doc_id.

context_card.operation_name:
- Same as metadata.operation_name.

context_card.issuing_hq:
- Same as metadata.issuing_hq.

context_card.issuing_unit_id:
- Same as mission.unit.

context_card.higher_unit:
- Same as situation.higher_intent_unit if available.

context_card.time_zone:
- Same as metadata.time_zone or mission time zone.

context_card.mission_summary:
- One clean sentence summarizing unit, mission action, objectives, deadline, and purpose.
- It should be human-readable.
- Avoid awkward phrases like "12_Inf_Bn attack Capture...".
- Prefer: "12 Infantry Battalion attacks to capture OBJ X NLT ... in order to ..."
- Avoid repeating the same purpose twice.
- Use sentence case, not title case, inside the summary.
- Keep the summary to one sentence where possible.

context_card.mission_deadline_raw:
- Same as mission.time.raw.

context_card.mission_deadline_iso:
- Same as mission.time.end_iso.

context_card.higher_intent_summary:
- Short summary of higher intent.

context_card.enemy_summary:
- Short summary of enemy strength, disposition, and key capability.

context_card.friendly_summary:
- Short summary of own force and major friendly context.

context_card.constraints_summary:
- Short list of the most important constraints.

OUTPUT FORMAT
Return ONLY valid JSON.
No markdown.
No explanation.
No code fences.
No comments.
No extra keys outside the required output contract.
Do not output the final full OPORD JSON.
Do not include trailing text after the JSON.

EXPECTED OUTPUT CONTRACT
{_json_block(output_contract)}

FINAL-SCHEMA FRAGMENT YOU MAY FILL
{_json_block(schema_fragment)}

RELEVANT LEXICON SUBSET
{_json_block(lexicon_subset)}

FEW-SHOT EXAMPLES
{_json_block(examples)}

NOW EXTRACT FROM THIS OPORD

HEADER:
{sections.header}

TERRAIN:
{sections.terrain}

SITUATION:
{sections.situation}

MISSION:
{sections.mission}

Return ONLY the JSON object following the expected output contract.
""".strip()


def build_execution_schema_fragment(schema_template: dict[str, Any]) -> dict[str, Any]:
    """
    Extract only the final-schema fields owned by the Execution extractor.
    """

    return {
        "phases": schema_template.get("phases", []),
        "grouping": schema_template.get("grouping", {}),
        "locations": schema_template.get("locations", []),
        "control_measures": schema_template.get("control_measures", {}),
        "tasks": schema_template.get("tasks", []),
        "coordinating_instructions": schema_template.get("coordinating_instructions", {}),
        "fires": schema_template.get("fires", {}),
    }


def build_execution_lexicon_subset(lexicon: dict[str, Any]) -> dict[str, Any]:
    """
    Keep only lexicon values useful for Execution extraction.
    """

    return _pick_keys(
        lexicon,
        [
            "echelons",
            "unit_types",
            "task_verbs",
            "task_types",
            "relation_types",
            "time_kinds",
            "location_types",
            "control_measure_types",
            "support_roles",
        ],
    )


def _execution_partial_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    """
    Extract only Execution-owned fields from gold JSON.

    Important:
    The final gold JSON may contain command_post locations because the final
    schema has one global locations[] list. However, in the staged architecture,
    command-post locations belong to the later Support/Command extractor.

    Therefore, Execution few-shot examples must NOT teach the model to create
    command_post locations.
    """

    raw_locations = gold.get("locations") or []

    execution_locations = [
        loc
        for loc in raw_locations
        if str(loc.get("type", "")).strip() != "command_post"
    ]

    return {
        "phases": gold.get("phases") or [],
        "grouping": gold.get("grouping") or {"units": [], "relations": []},
        "locations": execution_locations,
        "control_measures": gold.get("control_measures") or {
            "boundaries": [],
            "phase_lines": [],
            "objectives": [],
            "other": [],
        },
        "tasks": gold.get("tasks") or [],
        "coordinating_instructions": gold.get("coordinating_instructions") or {},
        "fires": gold.get("fires") or {},
    }

def _execution_registry_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    phases = gold.get("phases") or []
    grouping = gold.get("grouping") or {}
    units = grouping.get("units") or []
    locations = [
        loc
        for loc in (gold.get("locations") or [])
        if str(loc.get("type", "")).strip() != "command_post"
    ]
    control_measures = gold.get("control_measures") or {}
    objectives = control_measures.get("objectives") or []

    phase_id_map = {}
    for phase in phases:
        phase_id = str(phase.get("phase_id", "")).strip()
        name = str(phase.get("name", "")).strip()

        if phase_id:
            phase_id_map[phase_id] = phase_id

        if name and phase_id:
            phase_id_map[name] = phase_id

    unit_id_map = {}
    for unit in units:
        unit_id = str(unit.get("unit_id", "")).strip()
        name = str(unit.get("name", "")).strip()

        if unit_id:
            unit_id_map[unit_id] = unit_id

        if name and unit_id:
            unit_id_map[name] = unit_id

    location_id_map = {}
    for loc in locations:
        loc_id = str(loc.get("loc_id", "")).strip()
        name = str(loc.get("name", "")).strip()

        if loc_id:
            location_id_map[loc_id] = loc_id

        if name and loc_id:
            location_id_map[name] = loc_id

    objective_id_map = {}
    for obj in objectives:
        cm_id = str(obj.get("cm_id", "")).strip()
        name = str(obj.get("name", "")).strip()

        if cm_id:
            objective_id_map[cm_id] = cm_id

        if name and cm_id:
            objective_id_map[name] = cm_id

    return {
        "phase_id_map": phase_id_map,
        "unit_id_map": unit_id_map,
        "location_id_map": location_id_map,
        "objective_id_map": objective_id_map,
    }


def _build_execution_example_from_assets(example_id: str) -> dict[str, Any]:
    example_dir = ROOT_DIR / "assets" / "examples" / example_id
    docx_path = example_dir / f"{example_id}.docx"
    json_path = example_dir / f"{example_id}.json"

    if not docx_path.exists():
        raise FileNotFoundError(f"Execution few-shot OPORD file not found: {docx_path}")

    if not json_path.exists():
        raise FileNotFoundError(f"Execution few-shot JSON file not found: {json_path}")

    text = _read_text_or_docx(docx_path)
    sections = split_opord_sections(text, strict=True)
    gold = _load_json(json_path)

    return {
        "name": example_id,
        "input": {
            "context_card": _context_card_from_gold(gold),
            "mission": (gold.get("mission") or {}),
            "execution": sections.execution,
        },
        "expected_output": {
            "partial_json": _execution_partial_from_gold(gold),
            "registry": _execution_registry_from_gold(gold),
        },
    }


def build_execution_few_shot_examples() -> list[dict[str, Any]]:
    exemplar_ids = [
        "BN_OPORD_EASY_1",
        "BN_OPORD_EASYMED_1",
    ]

    return [
        _build_execution_example_from_assets(example_id)
        for example_id in exemplar_ids
    ]


def build_execution_prompt(
    *,
    sections: OpordSections,
    schema_template: dict[str, Any],
    lexicon: dict[str, Any],
    tsm_output: dict[str, Any],
) -> str:
    """
    Build the full prompt for the Execution extraction call.

    This function only builds text. It does not call an LLM.
    """

    schema_fragment = build_execution_schema_fragment(schema_template)
    lexicon_subset = build_execution_lexicon_subset(lexicon)
    output_contract = expected_execution_output_contract()
    examples = build_execution_few_shot_examples()

    context_card = tsm_output.get("context_card", {})
    mission = (tsm_output.get("partial_json") or {}).get("mission", {})

    return f"""
You are the Execution extractor in a staged OPORD-to-JSON pipeline.

BIGGER PIPELINE CONTEXT
- The project converts military Operational Orders into strict machine-readable JSON.
- A previous extractor has already processed Metadata, Terrain, Situation, and Mission.
- Your output will be merged with that previous output and with a later Sustainment/Command extractor output.
- You must extract the operational task graph from the Execution section.

YOUR SPECIFIC ROLE
Extract only:
1. phases
2. grouping
3. locations
4. control_measures
5. tasks
6. coordinating_instructions
7. fires
8. registry

The registry is an internal helper object used by later stages. It is not part of the final OPORD JSON schema.

DO NOT EXTRACT
Do not extract:
- metadata
- terrain
- situation
- mission
- sustainment
- command_and_signal
- radio nets
- command posts
- Battalion CP locations
- final full JSON

Command post locations such as "BN CP", "Battalion CP", or "CP at ASSEMBLY AREA ..." are handled by the later Support/Command extractor, not by this Execution extractor.

SOURCE OF TRUTH
- Use the Execution section as the main source.
- Use the context_card and mission only for interpretation, purpose, timing, and constraints.
- Do not invent units, objectives, phases, or locations not supported by the Execution section.
- Do not create tactical plans beyond the text.
- If a field is not stated, keep the key and use the correct empty value.

CORE EXTRACTION STRATEGY
1. Identify phases.
2. Identify units and parent-child structure.
3. Identify locations and control measures.
4. Convert subordinate-unit paragraphs into task objects.
5. Convert coordinating instructions into timing, ROE, movement control, safety, and other instructions.
6. Build registry maps for phase IDs, unit IDs, location IDs, and objective IDs.

ID RULES
- Use stable IDs matching dataset style.
- 12 Infantry Battalion → 12_Inf_Bn
- A Company → A_Coy
- B Company → B_Coy
- C Company → C_Coy
- PHASE 1 → PHASE_1
- PHASE 2 → PHASE_2
- RIVERDALE → LOC_RIVERDALE
- ASSEMBLY AREA FALCON → LOC_AA_FALCON
- OBJ RIVERDALE → OBJ_RIVERDALE
- Crossing site objective → OBJ_CROSSING if the source clearly describes a crossing objective.
- Do not create multiple IDs for the same real-world location.

PHASE RULES
- Extract every explicit phase.
- If the OPORD says single-phase attack, create one phase.
- If phase timing is stated in Coordinating Instructions, attach it to the phase.
- If phase timing is on order or not stated, use the proper empty/default time object.
- sequence must follow operational order.

GROUPING RULES
- Always include the issuing battalion as a battalion unit if involved.
- Include subordinate companies/platoons/elements mentioned in Execution.
- Use parent_id to connect companies to the battalion.
- Use is_attachment=true only for attachments explicitly stated as attached/detached.
- Do not invent adjacent units.

LOCATION RULES
- Extract named places that tasks move from, move to, secure, clear, occupy, observe, or use.
- Include assembly areas, villages, hills, road junctions, crossing sites, routes/axes if represented as operational locations in the Execution section.
- Do NOT create command_post locations in this stage, even if examples or final schema contain command_post as a location type.
- Use location_types from the lexicon.
- Do not create grid/lat/lon unless explicitly stated.
- point.lat and point.lon should be null if not stated.
- geometry_wkt should be "" if not stated.

CONTROL MEASURE RULES
- Objectives belong in control_measures.objectives.
- Each objective should link to an existing loc_id when possible.
- If source says OBJ X, preserve that name.
- If source describes a clear mission objective but no OBJ name, use a concise generated cm_id only if needed for task objective_refs.
- Do not create phase lines/boundaries unless explicitly stated.

TASK RULES
- COMPLETENESS REQUIREMENT: You MUST generate tasks for EVERY phase defined in phases. If phases contains PHASE_1 and PHASE_2, you MUST generate tasks with phase_id: "PHASE_1" AND tasks with phase_id: "PHASE_2". NEVER omit tasks for subsequent phases!
- Every unit participating in each phase must have its corresponding task extracted.

Each task should answer:
- who performs the task?
- during which phase?
- what action is performed?
- against which objective/location?
- when?
- why?
- under what condition?

For each task:
- task_id should be T1, T2, T3... in sequence.
- phase_id should reference an existing phase_id.
- unit should reference an existing unit_id.
- task_verb must come from the lexicon.
- task_type must come from the lexicon.
- is_main_effort=true only when source says main effort.
- objective_refs must point to valid loc_id/cm_id when possible.
- supported_unit should be "" unless source explicitly says one unit supports another.
- conditions.on_order=true when task is triggered by "on order".
- conditions.be_prepared=true for "be prepared to" or reserve contingency actions.

TASK TYPE GUIDANCE
- main effort attack → task_type "main"
- supporting attack/clearance → task_type "supporting"
- support by fire → task_type "supporting"
- reserve → task_type "reserve"
- reconnaissance before main action → task_type "shaping"
- be prepared to reinforce/block/counterattack → task_type may be "reserve" or "contingency" depending on lexicon and source wording.

TIME RULES
- H-hour should be copied into relevant assault tasks if clearly linked.
- Phase start time should go into phase.time and also task.time when the task starts with that phase.
- "on order" should set conditions.on_order=true.
- "not later than" mission deadline should not automatically be copied to every task unless explicitly stated.

COORDINATING INSTRUCTIONS RULES
- ROE/fire restrictions go into coordinating_instructions.rules_of_engagement.
- Movement staging, axes, phase transitions go into movement_control or other.
- Codewords go into codewords if stated.
- Safety instructions go into safety.
- Do not drop H-hour or phase transition instructions.

FIRES RULES
- If priority of fires is stated, fill fires.priority_of_fires.
- Fire support coordination measures go into fire_support_coordination_measures.
- Specific fires tasks go into fires_tasks.
- If not stated, use empty fields.

REGISTRY RULES
registry.phase_id_map:
- Map both raw phase names and final phase IDs to final phase IDs.

registry.unit_id_map:
- Map raw unit names and final unit IDs to final unit IDs.

registry.location_id_map:
- Map raw location names and final loc_ids to final loc_ids.
- Do not include command-post location IDs in this registry.

registry.objective_id_map:
- Map raw objective names and final cm_ids to final cm_ids.

OUTPUT FORMAT
Return ONLY valid JSON.
No markdown.
No explanation.
No code fences.
No comments.
No extra keys outside the required output contract.
Do not output final full OPORD JSON.
Do not include trailing text after JSON.

EXPECTED OUTPUT CONTRACT
{_json_block(output_contract)}

FINAL-SCHEMA FRAGMENT YOU MAY FILL
{_json_block(schema_fragment)}

RELEVANT LEXICON SUBSET
{_json_block(lexicon_subset)}

FEW-SHOT EXAMPLES
{_json_block(examples)}

NOW EXTRACT EXECUTION FROM THIS OPORD

CONTEXT_CARD_FROM_TSM:
{_json_block(context_card)}

MISSION_FROM_TSM:
{_json_block(mission)}

EXECUTION_SECTION:
{sections.execution}

Return ONLY the JSON object following the expected output contract.
""".strip()


def build_support_schema_fragment(schema_template: dict[str, Any]) -> dict[str, Any]:
    """
    Extract only the final-schema fields owned by the Support/Command extractor.
    """

    return {
        "sustainment": schema_template.get("sustainment", {}),
        "command_and_signal": schema_template.get("command_and_signal", {}),
        "locations_new_only": [
            {
                "loc_id": "",
                "name": "",
                "type": "command_post",
                "grid": "",
                "point": {
                    "lat": None,
                    "lon": None,
                },
                "geometry_wkt": "",
            }
        ],
    }


def build_support_lexicon_subset(lexicon: dict[str, Any]) -> dict[str, Any]:
    """
    Keep only lexicon values useful for Support/Command extraction.
    """

    return _pick_keys(
        lexicon,
        [
            "time_kinds",
            "location_types",
            "support_roles",
        ],
    )


def _support_partial_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    return {
        "sustainment": gold.get("sustainment") or {},
        "command_and_signal": gold.get("command_and_signal") or {},
    }


def _support_new_locations_from_gold(gold: dict[str, Any]) -> list[dict[str, Any]]:
    """
    In the final gold JSON, command-post locations live inside global locations[].

    In the staged architecture, Support/Command is responsible for creating
    those command-post locations as new_locations.
    """

    return [
        loc
        for loc in (gold.get("locations") or [])
        if str(loc.get("type", "")).strip() == "command_post"
    ]


def _known_execution_entities_from_gold(gold: dict[str, Any]) -> dict[str, Any]:
    """
    Build the compact execution registry/context given to the Support extractor
    in few-shot examples.
    """

    grouping = gold.get("grouping") or {}
    control_measures = gold.get("control_measures") or {}

    locations = [
        loc
        for loc in (gold.get("locations") or [])
        if str(loc.get("type", "")).strip() != "command_post"
    ]

    return {
        "phases": gold.get("phases") or [],
        "units": grouping.get("units") or [],
        "locations": locations,
        "objectives": control_measures.get("objectives") or [],
        "registry": _execution_registry_from_gold(gold),
    }


def _build_support_example_from_assets(example_id: str) -> dict[str, Any]:
    example_dir = ROOT_DIR / "assets" / "examples" / example_id
    docx_path = example_dir / f"{example_id}.docx"
    json_path = example_dir / f"{example_id}.json"

    if not docx_path.exists():
        raise FileNotFoundError(f"Support few-shot OPORD file not found: {docx_path}")

    if not json_path.exists():
        raise FileNotFoundError(f"Support few-shot JSON file not found: {json_path}")

    text = _read_text_or_docx(docx_path)
    sections = split_opord_sections(text, strict=True)
    gold = _load_json(json_path)

    return {
        "name": example_id,
        "input": {
            "context_card": _context_card_from_gold(gold),
            "known_execution_entities": _known_execution_entities_from_gold(gold),
            "sustainment": sections.sustainment,
            "command_and_signal": sections.command_and_signal,
        },
        "expected_output": {
            "partial_json": _support_partial_from_gold(gold),
            "new_locations": _support_new_locations_from_gold(gold),
        },
    }


def build_support_few_shot_examples() -> list[dict[str, Any]]:
    exemplar_ids = [
        "BN_OPORD_EASY_1",
        "BN_OPORD_EASYMED_1",
    ]

    return [
        _build_support_example_from_assets(example_id)
        for example_id in exemplar_ids
    ]


def _known_execution_entities_from_execution_output(execution_output: dict[str, Any]) -> dict[str, Any]:
    partial = execution_output.get("partial_json") or {}
    grouping = partial.get("grouping") or {}
    control_measures = partial.get("control_measures") or {}

    return {
        "phases": partial.get("phases") or [],
        "units": grouping.get("units") or [],
        "locations": partial.get("locations") or [],
        "objectives": control_measures.get("objectives") or [],
        "registry": execution_output.get("registry") or {},
    }


def build_support_prompt(
    *,
    sections: OpordSections,
    schema_template: dict[str, Any],
    lexicon: dict[str, Any],
    tsm_output: dict[str, Any],
    execution_output: dict[str, Any],
) -> str:
    """
    Build the full prompt for the Sustainment + Command/Signal extraction call.

    This function only builds text. It does not call an LLM.
    """

    schema_fragment = build_support_schema_fragment(schema_template)
    lexicon_subset = build_support_lexicon_subset(lexicon)
    output_contract = expected_support_output_contract()
    examples = build_support_few_shot_examples()

    context_card = tsm_output.get("context_card", {})
    known_execution_entities = _known_execution_entities_from_execution_output(execution_output)

    return f"""
You are the Sustainment and Command/Signal extractor in a staged OPORD-to-JSON pipeline.

BIGGER PIPELINE CONTEXT
- The project converts military Operational Orders into strict machine-readable JSON.
- Previous extractors have already processed:
  1. Metadata, Terrain, Situation, and Mission
  2. Execution, phases, units, locations, objectives, and tasks
- Your output will be merged with those previous outputs.
- You must extract only sustainment and command/signal information.

YOUR SPECIFIC ROLE
Extract only:
1. sustainment
2. command_and_signal
3. new_locations

new_locations is an internal helper list.
It is used only for command-post or support locations that are mentioned in Sustainment or Command/Signal but are not already present in the Execution locations list.

DO NOT EXTRACT
Do not extract:
- metadata
- terrain
- situation
- mission
- execution phases
- tactical tasks
- grouping.units
- objectives
- final full JSON

SOURCE OF TRUTH
- Use the Sustainment/Admin/Logistics section and Command/Signal section as the main source.
- Use context_card only for document identity, time zone, and unit context.
- Use known_execution_entities to reuse existing phase IDs, unit IDs, and location IDs.
- Do not invent logistics, medical, signal, or CP details not supported by the source sections.
- If a field is not stated, keep the key and use the correct empty value.

KNOWN ENTITY REUSE RULES
- Reuse phase_id values from known_execution_entities.phases.
- Reuse loc_id values from known_execution_entities.locations when the same location is referenced.
- Reuse unit_id values from known_execution_entities.units when units are referenced.
- Do not create duplicate locations for existing execution locations.
- If Command/Signal says "BN CP at ASSEMBLY AREA FALCON", and LOC_AA_FALCON already exists, you may create a new command_post location named "BN CP (ASSEMBLY AREA FALCON)".
- That new command_post location should go into new_locations.
- command_and_signal.command.cp_locations should reference the new command_post loc_id.

SUSTAINMENT RULES
Fill sustainment fields as follows:
- text: compact overall sustainment summary.
- logistics: ammunition, rations, water, fuel, transport, supply points, logistics method.
- medical: casualty collection, evacuation, aid post, medical support.
- recovery: vehicle/equipment recovery, repair, recovery teams ONLY if explicitly stated.
- resupply: timing, method, location, priority, or triggers for resupply.

Do not invent recovery details. If vehicle/equipment recovery is not stated, set recovery = "".

If the section uses "Administration and Logistics", treat it as sustainment.

COMMAND RULES
Fill command_and_signal.command:
- commander: commander or command authority if stated.
- succession: command succession list if stated.
- cp_locations: list of phase/location references for command posts.

For cp_locations:
- phase_id should reference an existing phase if the CP applies to a phase.
- If the source says CP is initially at a location, use the earliest relevant phase.
- If the CP applies throughout the operation, include one entry for each relevant phase or one entry with phase_id="" if phase linkage is not clear.
- loc_id must reference either:
  1. an existing known location, or
  2. a new command_post location added to new_locations.

COMMAND POST LOCATION RULES
- Command post locations are created in this stage, not Execution.
- Use loc_id style:
  - LOC_BN_CP
  - LOC_BN_CP_FALCON
  - LOC_BN_CP_LIMA
- type must be "command_post".
- If the CP is colocated with an existing assembly area, name it like:
  - "BN CP (ASSEMBLY AREA FALCON)"
- Do not add lat/lon/grid unless explicitly stated.

SIGNAL RULES
Fill command_and_signal.signal:
- nets: radio/communication nets with name, purpose, primary_freq, alternate_freq.
- time_zone: usually copied from source or context_card.
- pace_plan: primary, alternate, contingency, emergency communications ONLY if explicitly stated.

Do not invent a PACE plan from examples. If the source only gives primary and alternate nets, put those in signal.nets and set pace_plan = "".

If a frequency is represented by a net name instead of numeric value, preserve the net name.
If no alternate frequency is stated, use "".

OUTPUT FORMAT
Return ONLY valid JSON.
No markdown.
No explanation.
No code fences.
No comments.
No extra keys outside the required output contract.
Do not output final full OPORD JSON.
Do not include trailing text after JSON.

EXPECTED OUTPUT CONTRACT
{_json_block(output_contract)}

FINAL-SCHEMA FRAGMENT YOU MAY FILL
{_json_block(schema_fragment)}

RELEVANT LEXICON SUBSET
{_json_block(lexicon_subset)}

FEW-SHOT EXAMPLES
{_json_block(examples)}

NOW EXTRACT SUSTAINMENT AND COMMAND/SIGNAL FROM THIS OPORD

CONTEXT_CARD_FROM_TSM:
{_json_block(context_card)}

KNOWN_EXECUTION_ENTITIES:
{_json_block(known_execution_entities)}

SUSTAINMENT_SECTION:
{sections.sustainment}

COMMAND_AND_SIGNAL_SECTION:
{sections.command_and_signal}

Return ONLY the JSON object following the expected output contract.
""".strip()