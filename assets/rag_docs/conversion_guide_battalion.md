# Conversion Guide – Battalion OPORD → JSON (v1.0)

This guide explains **how to convert a battalion-level operation order (OPORD)** into the JSON format defined in:

- `schema_reference.md` (structure)
- `lexicon_reference.md` (controlled vocabularies)

It is written to be usable by a **medium-size LLM or rule-based pipeline**. If you follow these steps carefully, you should obtain a **consistent, machine-checkable JSON** representation of the OPORD.

---

## 1\. Scope and assumptions

### 1.1 Scope

This guide is for:

- **Battalion-level** OPORDs (BN issuing orders to its companies / platoons).
- Classical **five-paragraph orders** (Situation, Mission, Execution, Sustainment, Command & Signal), including variants.
- OPORDs similar in style and complexity to `OO33` and doctrine examples (FM 5-0 / FM 6-0 formats).

### 1.2 What you assume about the input

- Input is **text** (possibly ASR transcript) of a _single_ OPORD.
- Paragraph headings may be explicit (e.g., `1. Situation`, `2. Mission`) or implicit but usually follow doctrinal structure.
- OPORD may be messy: abbreviations, line breaks, numbering inconsistencies.

### 1.3 What you must produce

- A **single JSON object** matching `schema_reference.md`.
- All **IDs** (`unit_id`, `task_id`, `loc_id`, `cm_id`, `phase_id`, …) must be unique and cross-consistent.
- **Controlled fields** use only values defined in `lexicon_reference.md` (e.g., `task_verb`, `echelon`, `task_type`, `relation_type`, `time.kind`).

---

## 2\. High-level pipeline

The conversion should follow this **logical sequence**:

1.  **Normalize & pre-segment** the OPORD text.
2.  **Identify the main sections** (Situation, Mission, Execution, etc.).
3.  **Fill top-level metadata** and **mission**.
4.  **Build the unit grouping** (`grouping.units` and `grouping.relations`).
5.  **Extract locations and control measures** (`locations`, `control_measures`).
6.  **Define phases**, if present (`phases`).
7.  **Extract tasks** for each subordinate unit (`tasks[]`).
8.  **Fill narrative sections**: `situation`, `fires`, `sustainment`, `command_and_signal`, `coordinating_instructions`.
9.  **Populate annotations** (`annotations`).
10. Run a **consistency check / validator** (not in this file, but the guide assumes it exists).

You may implement this as **multiple LLM calls** (one per step) or a single call that internally follows these steps.

---

## 3\. Step 1 – Normalize and pre-segment the OPORD

### 3.1 Cleanup

- Remove obvious OCR noise, duplicated headers, page numbers.
- Normalize whitespace: collapse multiple spaces, fix broken words when clear.
- Keep all **semantic content** intact (do not throw away any sentences that could contain tasks or groupings).

### 3.2 Rough segmentation into logical blocks

Try to identify:

- **Header block** – OPORD number, date, issuing HQ, classification.
- **Body blocks** – Typically labelled or implied:

  - Situation
  - Mission
  - Execution
  - Sustainment
  - Command and Signal

If section headings are missing or weak, use **cues**:

- “1. Situation” / “I. Situation” / “SITUATION”
- “2. Mission” / “MISSION”
- “3. Execution” / “EXECUTION” (often contains subheadings like “a. Concept of Operations”, “b. Tasks to Subordinate Units”).
- “4. Sustainment” / “Service Support”
- “5. Command and Signal”

Store these boundaries in your internal representation, e.g.:

- `section_situation_text`
- `section_mission_text`
- `section_execution_text`
- `section_sustainment_text`
- `section_command_signal_text`

---

## 4\. Step 2 – Fill top-level metadata and mission

### 4.1 Fill `schema_version`, `doc_id`, `echelon`

- `schema_version`: always `"battalion_opord_v1"` (or current agreed version).
- `doc_id`: derive from OPORD number / file name (e.g., `"BN_OPORD_0033"`).
- `echelon`: `"battalion"` (for this scope).

### 4.2 Fill `metadata`

Extract from header:

- `date`: OPORD date if present.
- `time_zone`: e.g., `"Z"`, `"IST"`.
- `issuing_hq`: the battalion’s HQ name.
- `higher_hq`: immediate higher formation.
- `ref_docs`: any referenced doctrine or op plans.
- `map`, `grid_system`: from the OPORD header if stated.
- Everything else, put in `metadata.notes` if useful.

### 4.3 Extract the mission statement

Find the **one-sentence mission statement** in the Mission section (or sometimes at end of Situation/Execution). Typical pattern:

> “1 PARA (SF) Battalion will **capture** TOWN X **NLT** 041200H in order to **deny enemy use of** ROUTE Y.”

- Set `mission.raw_text` to the **full mission sentence** as-is.
- Split it conceptually into **who–what–where–when–why**:

  - `who`: main unit (usually issuing BN).
  - `what`: main action (short summary, often a concise rephrase).
  - `where`: main objective / area.
  - `when`: create a `TimeSpec`:

    - If there is explicit timing, `kind` may be `absolute` or `no_later_than`.
    - Fill `raw` with the exact phrase (“NLT 041200H JAN 25”).
    - Fill `start_iso` if you can reasonably derive a date-time.

  - `why`: “in order to …” part (commander’s intent condensed).

If the mission is only implicit:

- Still fill `mission.raw_text` as the **best single-sentence summary**.
- Other fields (`what`, `where`, `why`) can be left empty or approximated cautiously.

---

## 5\. Step 3 – Build grouping (units and relations)

You now construct `grouping.units` and `grouping.relations` based on:

- **Task Organization** (often Annex A / “Task Organization” or in Execution).
- **Attachments and detachments** (in Situation or Execution).
- Any explicit listing of subordinate companies, platoons, detachments, supporting units.

### 5.1 Identify units

1.  List every **subordinate unit** mentioned as having tasks or a clear role:

    - Companies (A, B, C, D, Support Company, Reserve, etc.).
    - Platoons and sub-platoons (e.g., “AT Det”, “Mortar Platoon”).
    - Supporting units (artillery battalion, FOO party, BFSR, engineers, ATGM detachments, etc.).
    - BN HQ itself.

2.  For each, create a `GroupingUnit` entry:

    - `unit_id`: follow ID convention (e.g., `"COY_A"`, `"PL_ATGM1"`, `"DET_BFSR"`).
    - `name`: exact OPORD term (“A Company”, “ATGM Det 1”).
    - `echelon`: from lexicon (`company`, `platoon`, `detachment`, etc.).
    - `unit_type`: best mapping from `lexicon.unit_types`.
    - `parent_unit_id`: BN-level units have `parent_unit_id` of BN; platoons under a company, etc., if structure is clear.
    - `is_issuing_hq`: `true` for the battalion HQ only.
    - `notes`: any extra descriptions.

### 5.2 Attachments and relationships

For relationships like “ATGM Det attached to A Company”:

- Create a `grouping.relations` entry:

  - `relation_id`: e.g., `"REL_1"`.
  - `from_unit`: `"DET_ATGM1"`.
  - `to_unit`: `"COY_A"`.
  - `relation_type`: choose from lexicon – here `"attached"`.
  - `description`: free text if something needs clarifying.

If a unit is “under command of” or “in support of” another, use appropriate `relation_type` values from lexicon.

**Important:** Every `tasks[].unit` must refer to a **unit defined here**.

---

## 6\. Step 4 – Extract locations and control measures

### 6.1 Identify locations

From Situation and Execution, find **named geographic features**:

- Towns, villages, localities.
- Bridges, rivers, roads, crossroads.
- Battle positions, assembly areas, deployment areas.

For each distinct named place that appears as an **objective or key reference**, create a `Location`:

- `loc_id`: e.g., `"LOC_TOWN_X"`, `"LOC_RIVER_N"`.
- `name`: as given in text.
- `type`: from `lexicon.location_types` if clear (`town`, `bridge`, `river`, `battle_position`, etc.).
- `grid`: grid reference if provided.
- `description`: any extra phrase useful for clarifying (“north of town”, “east bank”).

### 6.2 Control measures

From Execution and Coordinating Instructions, identify doctrinal **control measures**:

- Objectives (often “OBJ ALPHA”, “OBJ BRAVO”).
- Phase lines (“PL RED”, “PL BLUE”).
- Boundaries (“BN boundary between COY A and COY B”).
- Axes of advance, assembly areas, attack positions, etc.

Map them into `control_measures`:

- **objectives\[\]** – for named objectives:

  - `cm_id`: e.g., `"OBJ_ALPHA"`.
  - `name`: same as `cm_id` text (“OBJ ALPHA”).
  - `loc_id`: if the objective is a physical place, link to `locations[].loc_id` if made.
  - `description`: what it means (e.g., “town center of XYZ”).

- **phase_lines\[\]** – for named PLs:

  - `cm_id`: `"PL_RED"`, `name`: same.
  - `description`: e.g., “line running east-west through grid …”.

- **boundaries\[\]** – for AO boundaries between units.
- **other\[\]** – for anything else (attack positions, assembly areas, etc.), with `type` from `lexicon.control_measure_types`.

**Linkage**:

- Later, tasks can reference `cm_id` via `tasks[].control_measures[]`.
- Coordinating instructions can reference them via `coordinating_instructions.control_measures_refs`.

---

## 7\. Step 5 – Define phases

If the OPORD explicitly divides operations into phases (“Phase 1: Infiltration; Phase 2: Attack; Phase 3: Consolidation”), define `phases[]`.

For each phase:

- `phase_id`: `"P1"`, `"P2"`, etc.
- `name`: “Infiltration”, “Assault”, etc.
- `sequence`: 1, 2, 3, …
- `description`: one or two sentences summarizing what happens.
- `time_window`: `TimeSpec` if any overall timing is given for the phase.

When later assigning tasks, set `tasks[].phase_id` to the phase where the task mainly belongs.

If the OPORD does not explicitly name phases, `phases` can be empty.

---

## 8\. Step 6 – Extract tasks for subordinate units

This is the **core** of the conversion.

### 8.1 Where tasks usually are

Look mainly in **Execution** section, especially:

- “a. Concept of Operations” – describes overall scheme.
- “b. Tasks to Subordinate Units” – where each company is given a task.
- Subparagraphs describing roles of support units (mortars, ATGM, BFSR, engineers, etc.).

Sometimes some tasks appear in **Coordinating Instructions** or **Sustainment** (e.g., convoy escorts).

### 8.2 Identify task-bearing sentences

For each subordinate unit from `grouping.units`:

1.  Search Execution (and relevant sections) for sentences where that unit is **subject** of an order.

    - Example patterns:

      - “A Company will capture TOWN X …”
      - “B Company will act as reserve …”
      - “ATGM Platoon will establish blocking positions …”

2.  For each such sentence (or tightly related sentence pair), create a **Task** object.

### 8.3 Fill core task fields

For each Task:

- `task_id`: unique ID, e.g., `"T1"`, `"T2"`, `"T3a"`.
- `unit`: the `unit_id` from `grouping.units` for that unit.
- `supported_unit`: if sentence says “in support of X” or “in support of A Coy”, put the relevant `unit_id` here.
- `task_verb`:

  - Identify the **main doctrinal verb** from lexicon: `capture`, `clear`, `defend`, `block`, `delay`, `screen`, etc.
  - If multiple verbs appear, pick the **one that expresses the main action** (e.g., “attack and capture” → `capture`).

- `task_type`:

  - Use `main` if this is clearly the main effort for that unit or overall maneuver.
  - Use `shaping` for fixing, blocking, isolating, or support-by-fire tasks.
  - Use `preliminary` for induction, occupation of forming-up places (FUP), infiltration, etc.
  - Use `reserve`, `security`, `reconnaissance`, or `contingency` if clearly so.
  - Use `be_prepared` for “be prepared to…” tasks (also set `conditions.be_prepared = true`).

### 8.4 Objective and location references

From the same sentence:

- Identify **where** the unit is acting:

  - Specific town, locality, objective, bridge, etc.
  - Map to an existing `loc_id` or `cm_id` if already defined; otherwise, create a new `locations` entry.

Fill:

- `objective_refs`:

  - For each main objective/loc, add an `ObjectiveRef`:

    - `loc_id`: a `locations[].loc_id` or an objective’s `cm_id` (depending on model design – pick one convention and stick to it).
    - `description`: if the text says “north of town”, “east of river”, record that nuance here.

- `location_refs`: (optional)

  - If you want to refer to raw `loc_id` without extra description.

### 8.5 Time and phase for tasks

From the sentence or surrounding sentences:

- If there is explicit timing (“NLT 041200H”, “during Phase 2”), create a `TimeSpec`:

  ```json
  "time": {
    "kind": "no_later_than",
    "raw": "NLT 041200H JAN 25",
    "start_iso": "2025-01-04T12:00:00Z",
    "end_iso": null,
    "phase_ref": null
  }
  ```

- If timing is only tied to phase (“In Phase 1, A Coy will …”), set `time.kind = "phase_relative"` and `time.phase_ref = "P1"`; keep `raw` as the phrase.
- If no timing is given at all, set `time.kind = "none"` and `time.raw` to empty string or some placeholder like `"unspecified"`.

Set:

- `phase_id`: to the phase where this task is executed, if phases exist.

### 8.6 Conditions and purpose

From the sentence:

- If phrasing includes “on order” / “on signal” → set:

  ```json
  "conditions": {
    "trigger": "on order of BN Cdr",
    "end_state": null,
    "on_order": true,
    "be_prepared": false
  }
  ```

- If “be prepared to …” → `be_prepared = true`.
- If the order explicitly states an **end state** (“so that enemy cannot cross the river”), put this in `conditions.end_state`.

The **purpose** (why) is usually expressed as:

- “in order to …” or “… so that …”.

Put that phrase in `task.purpose`. If not clear, leave empty.

### 8.7 Control measures referenced by the task

If the sentence ties the task to control measures (“up to PL RED”, “on OBJ ALPHA”, “on crossing PL BLUE”), add those `cm_id` to:

- `tasks[].control_measures`: list of `cm_id`.

### 8.8 Task hierarchy (parent-child tasks)

If one task sentence clearly lists **sub-actions** (e.g. main assault and later consolidation by same unit), you may either:

- Keep them as **separate tasks** with distinct `task_id` and `parent_id` referencing the first.
- Or model them as a single task with a broader description.

Use `parent_id` when multiple tasks are clearly subordinate to a larger mission for the same unit.

### 8.9 Example (abstract, not from any real doc)

OPORD text (paraphrased):

> “A Company will capture TOWN X NLT 041200H in order to deny the enemy use of ROUTE Y.”

Resulting Task:

```json
{
  "task_id": "T1",
  "unit": "COY_A",
  "supported_unit": null,
  "task_type": "main",
  "task_verb": "capture",
  "objective_refs": [
    {
      "loc_id": "LOC_TOWN_X",
      "description": ""
    }
  ],
  "location_refs": [],
  "time": {
    "kind": "no_later_than",
    "raw": "NLT 041200H",
    "start_iso": null,
    "end_iso": null,
    "phase_ref": null
  },
  "phase_id": null,
  "conditions": {
    "trigger": null,
    "end_state": "enemy cannot use ROUTE Y",
    "on_order": false,
    "be_prepared": false
  },
  "purpose": "deny the enemy use of ROUTE Y",
  "control_measures": [],
  "parent_id": null,
  "notes": ""
}
```

---

## 9\. Step 7 – Fill narrative sections

After tasks are created, fill the **supporting narrative sections** with concise summaries.

### 9.1 `situation`

Use `section_situation_text`:

- `enemy`: concise summary of enemy forces (composition, location, capabilities).
- `friendly`: summary of higher HQ intent, adjacent units, and key friendly facts.
- `attachments_detachments`: narrative list of attachments and detachments (structure itself is in `grouping`).
- `terrain_and_weather`: short key points (what matters for operations).
- `civil_considerations`: if any relevant civilian aspects.

### 9.2 `fires`

From Execution or fires annex:

- `concept`: overall fire support plan (“mortars in direct support of A Coy”, etc.).
- `priorities`: if priorities by phase / unit are given.
- `fire_support_units`: narrative list of units providing fires.
- `tasks`: if there are fire-specific actions not already modelled as `tasks[]`.

If fires are simple and already captured in `tasks`, keep `fires` short.

### 9.3 `sustainment`

From Sustainment section:

- `logistics`: supply, transport, resupply plans.
- `medical`: evacuation routes, aid posts.
- `personnel`: replacements, stragglers.
- `other`: any additional support info.

### 9.4 `command_and_signal`

From Command and Signal section:

- `command`: location of battalion HQ, succession of command, liaison.
- `signal`: radio nets, key comms instructions, brevity codes.

### 9.5 `coordinating_instructions`

From Execution or explicit Coordinating Instructions section:

- `general`: all instructions that apply to **two or more units** (timings for H-Hour, coordination of movement, ROE, etc.).
- `control_measures_refs`: list of `cm_id` referred to in this section.
- `timelines`: if important events have times, you can capture them as:

  ```json
  {
    "description": "H-Hour",
    "time": {
      "kind": "absolute",
      "raw": "H-hour 041000H",
      "start_iso": null,
      "end_iso": null,
      "phase_ref": null
    }
  }
  ```

---

## 10\. Step 8 – Populate annotations

Fill `annotations` mainly for traceability:

- `source_doc`: filename or OPORD number (e.g., `"OO33_unprotected.doc"`).
- `source_pages`: page range if relevant.
- `comments`: anything that would help a human reviewer understand decisions.

These fields are **not required** for execution but help in debugging and evaluation.

---

## 11\. Handling ambiguity and conflicts

### 11.1 Conflicting interpretations

If a sentence can be interpreted in multiple ways:

- Prefer the interpretation that best fits **doctrine** and **lexicon terms**.
- Record an explanation in `task.notes` or `annotations.comments` if important.

### 11.2 Missing information

If a field is logically required but not present in text:

- For **controlled fields** (e.g., `task_verb`, `time.kind`):

  - Choose a safe default if doctrinally obvious (“defend” for “hold position”).
  - If truly unclear, leave it empty (null) rather than inventing unrealistic actions.

- For **IDs and references**:

  - Never point to an ID that doesn’t exist in the appropriate array.
  - It is better to omit a reference than to invent a unit or location.

### 11.3 Non-doctrinal language

If OPORD uses informal language (“push forward”, “grab that place”):

- Map to the **closest doctrinal verb** (`attack`, `capture`, `secure`, etc.).
- Use `notes` to log any nuance lost in mapping.

---

## 12\. Minimal completeness checklist

Before running the validator, check:

1.  **Root fields**

    - `schema_version` is set.
    - `doc_id` is non-empty.
    - `echelon` = `"battalion"`.

2.  **Mission**

    - `mission.raw_text` is filled.
    - `mission.who`, `mission.what`, `mission.where`, `mission.why` filled when possible.

3.  **Grouping**

    - `grouping.units` is non-empty and includes:

      - the battalion HQ,
      - all subordinate companies and key platoons mentioned.

    - Each `unit_id` is unique.

4.  **Tasks**

    - `tasks` is non-empty.
    - Every subordinate company / det / platoon that gets an order has at least one `task`.
    - Each `task` has a valid `unit` referencing `grouping.units`.
    - Each `task` has a `task_verb` from lexicon.
    - `task_type` is set appropriately where clear.

5.  **References**

    - All `loc_id` in `objective_refs` / `location_refs` exist in `locations`.
    - All `cm_id` referred to in tasks / coordinating instructions exist in `control_measures`.
    - All `phase_id` used in tasks exist in `phases`.

6.  **Controlled fields**

    - `echelon`, `unit_type`, `task_verb`, `task_type`, `relation_type`, `time.kind`, `location.type`, `control_measures.other[].type` use allowed values.

---

## 13\. Suggested multi-step prompting pattern (for LLM-based pipeline)

If you implement this conversion with an LLM, you can structure prompts to reduce hallucinations:

1.  **Step A – Structural analysis (no JSON yet)**

    - Ask the model to identify:

      - Sections,
      - unit list with rough roles,
      - main mission sentence,
      - named locations and control measures.

2.  **Step B – Grouping JSON**

    - Provide the schema snippet just for `grouping` and ask the model to output **only** `grouping` in JSON.

3.  **Step C – Locations and control measures JSON**

    - Then ask it to output `locations` and `control_measures`, based on previously agreed names.

4.  **Step D – Tasks JSON**

    - Provide:

      - `grouping`, `locations`, `control_measures`, `phases` (if any) as context.
      - Clear instructions to **only use existing IDs**.
      - Ask for `tasks` array only.

5.  **Step E – Narrative sections**

    - Finally, generate `situation`, `fires`, `sustainment`, `command_and_signal`, `coordinating_instructions`, `annotations`.

6.  **Step F – Merge & validate**

    - Merge all partial JSON chunks under the root object.
    - Run the Python validator (separate code) to catch any schema or lexicon violations.

Doing it in stages reduces the chance that the model will invent new units / IDs / control measures in later steps.

---

This `conversion_guide_battalion.md` describes, in operational terms, **how to map a real battalion OPORD** into the structured JSON defined in `schema_reference.md`, using vocabularies from `lexicon_reference.md`.
