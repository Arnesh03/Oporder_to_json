# Battalion OPORD JSON Schema Reference (v1.0)

This document defines the **JSON structure** used to represent a **single battalion-level operation order (OPORD)** in a machine-readable form.

It is intended to be:

- **Strict enough** for reliable parsing and validation.
- **General enough** to handle realistic battalion OPORDs (like OO33 and similar).
- **Friendly to LLMs**, when used with:

  - the **doctrine lexicon** (controlled vocabularies) and
  - the **conversion guide** (how to map text → schema).

All field names and types in this document are **normative**: converters should follow them exactly.

---

## 1\. Global conventions

### 1.1 JSON document type

The root is a **single JSON object** representing one OPORD:

```json
{
  "schema_version": "battalion_opord_v1",
  "doc_id": "BN_OPORD_0033",
  "echelon": "battalion",
  ...
}
```

### 1.2 IDs and cross-references

Many objects use **IDs**:

- `unit_id`, `task_id`, `loc_id`, `phase_id`, `cm_id`, `relation_id`, …
- IDs are strings; they must be **unique** within their own collection.
- Some fields reference these IDs (e.g., `tasks[].unit` must match some `grouping.units[].unit_id`).

ID **format** is not enforced by the schema, but by convention:

- Battalion IDs, company IDs, etc. may follow prefixes from the lexicon (`BN_`, `COY_`, `PL_`, `LOC_`, `OBJ_`, `T1`, `T2`, …).

### 1.3 Controlled vs free-text fields

Some fields must use **controlled vocabularies** from the doctrine lexicon:

- Examples: `echelon`, `unit_type`, `task_verb`, `task_type`, `relation_type`, `time.kind`, `location.type`, etc.

Other fields are **free text**:

- Examples: `purpose`, `situation.enemy`, `sustainment.logistics`.

**Rule for converters / LLMs**:

- When a field is controlled, **pick one of the allowed values** from the lexicon.
- If no value fits, leave it empty or choose the closest doctrinal term; do **not invent random strings**.

### 1.4 Time representation

Times are stored in a dedicated **`TimeSpec`** object:

```json
{
  "kind": "no_later_than",
  "raw": "NLT 041200H JAN 25",
  "start_iso": "2025-01-04T12:00:00Z",
  "end_iso": null,
  "phase_ref": "P1"
}
```

- `kind`: semantic category (`absolute`, `no_later_than`, `window`, `phase_relative`, `on_or_after`, `none`, …).
- `raw`: original text expression from the OPORD.
- `start_iso` / `end_iso`: ISO-8601 timestamps where they can be reasonably derived.
- `phase_ref`: optional reference to `phases[].phase_id` when the time is tied to a phase.

---

## 2\. Top-level object

### 2.1 Fields overview

The root JSON object has the following main fields:

- `schema_version` (string, required)
- `doc_id` (string, required)
- `title` (string, optional)
- `classification` (string, optional)
- `echelon` (string, required)
- `metadata` (object, required)
- `mission` (object, required)
- `situation` (object, required)
- `phases` (array of objects, optional but recommended)
- `grouping` (object, required)
- `locations` (array of objects, optional)
- `control_measures` (object, optional)
- `tasks` (array of objects, required, non-empty)
- `fires` (object, optional)
- `sustainment` (object, optional)
- `command_and_signal` (object, optional)
- `coordinating_instructions` (object, optional)
- `annotations` (object, optional)

---

## 3\. Metadata and basic fields

### 3.1 `schema_version`

- **Type**: string (required)
- **Example**: `"battalion_opord_v1"`
- **Meaning**: identifies which schema version this document follows.
- **Rule**: converters must set this to the agreed version string.

### 3.2 `doc_id`

- **Type**: string (required)
- **Example**: `"BN_OPORD_0033"`
- **Meaning**: unique identifier for this OPORD within the dataset/system.
- **Source**: can be derived from the OPORD number or filename.

### 3.3 `title`

- **Type**: string (optional)
- **Example**: `"1 PARA (SF) Battalion OPORD 0033"`
- **Meaning**: human-readable title or short description of the order.

### 3.4 `classification`

- **Type**: string (optional)
- **Examples**: `"UNCLASSIFIED"`, `"SECRET"`, `"TRAINING"`
- **Meaning**: security classification or marking.

### 3.5 `echelon`

- **Type**: string (required)
- **Allowed values**: from `lexicon.echelons` (e.g., `"battalion"`, `"brigade"`, `"division"`)
- **Example**: `"battalion"`
- **Meaning**: primary echelon of the issuing HQ. For our scope this will typically be `"battalion"`.

### 3.6 `metadata`

- **Type**: object (required)

Fields inside `metadata`:

- `date` (string, optional)

  - Free text or ISO date, e.g. `"2025-01-04"`.

- `time_zone` (string, optional)

  - Example: `"Z"`, `"IST"`.

- `issuing_hq` (string, optional)

  - Example: `"1 PARA (SF) Battalion"`.

- `higher_hq` (string, optional)

  - Example: `"X Brigade"`.

- `ref_docs` (array of strings, optional)

  - Example: `["FM 5-0", "FM 6-0"]`.

- `map` (string, optional)

  - Example: `"1:50,000, Sheet 23"`.

- `grid_system` (string, optional)

  - Example: `"UTM"`.

- `notes` (string, optional)

  - Any extra metadata that doesn’t fit elsewhere.

---

## 4\. Mission

The **mission** section captures the classic **who–what–where–when–why** of the OPORD.

### 4.1 `mission`

- **Type**: object (required)

Fields:

- `raw_text` (string, required)

  - The full mission statement in natural language (e.g., the paragraph 2 mission sentence).

- `who` (string, optional)

  - The main unit executing the mission (e.g., `"1 PARA (SF) Battalion"`).

- `what` (string, optional)

  - Short doctrinal description of the main action (e.g., `"capture town KIGALI"`).

- `where` (string, optional)

  - Main area or objective (may reference named locations).

- `when` (object `TimeSpec`, optional)

  - Timing of the mission if explicitly given (e.g., “from 041200H Jan 25”).

- `why` (string, optional)

  - The purpose / intent (“in order to…”).

**Rule for converters**:

- Always fill `raw_text`.
- The other fields are structured extractions when they can be clearly identified.

---

## 5\. Situation

### 5.1 `situation`

- **Type**: object (required)

Fields inside `situation`:

- `enemy` (string, optional)

  - Key points of enemy composition, disposition, capabilities, and intentions relevant to this order.

- `friendly` (string, optional)

  - Higher, adjacent, and supporting friendly forces’ situation.

- `attachments_detachments` (string, optional)

  - Summary of attachments and detachments relevant at BN level (this is narrative; structure for units themselves is in `grouping`).

- `terrain_and_weather` (string, optional)

  - Key terrain, weather, and other environmental details that affect operations.

- `civil_considerations` (string, optional)

  - Any civil population / infrastructure factors, if present.

---

## 6\. Phases

Operations are often described in **phases**.

### 6.1 `phases`

- **Type**: array of objects (optional but recommended)

Each element is a **`Phase`**:

Fields:

- `phase_id` (string, required)

  - Unique ID for this phase (e.g., `"P1"`, `"P2"`).

- `name` (string, optional)

  - Human-readable label (e.g., `"Infiltration Phase"`).

- `sequence` (integer, optional)

  - Relative order (1, 2, 3, …).

- `description` (string, optional)

  - Short description of what happens in this phase.

- `time_window` (`TimeSpec`, optional)

  - Overall time window if phases are time-bounded.

**Cross-reference**:

- `tasks[].phase_id` should refer to some `phase_id` here.

---

## 7\. Grouping (Units and Relations)

The **grouping** section describes **which units exist** and **how they relate** (attached, OPCON, in support of, etc.).

### 7.1 `grouping`

- **Type**: object (required)

Fields:

- `units` (array of `GroupingUnit`, required, non-empty)
- `relations` (array of `UnitRelation`, optional)

### 7.2 `grouping.units[]` – GroupingUnit

Each unit in the battalion’s structure (including attached/detached) is described as:

Fields:

- `unit_id` (string, required)

  - Unique technical ID (e.g., `"COY_A"`, `"PL_ATGM"`, `"BN_MAIN"`).
  - Used by tasks and relations.

- `name` (string, required)

  - Human name from OPORD (e.g., `"A Company"`, `"ATGM Det"`).

- `echelon` (string, optional)

  - From `lexicon.echelons` (e.g., `"company"`, `"platoon"`).

- `unit_type` (string, optional)

  - From `lexicon.unit_types` when possible (e.g., `"InfantryCompany"`, `"ATGMDetachment"`).

- `parent_unit_id` (string, optional)

  - If this unit is subordinate to another unit in the grouping, reference that unit’s `unit_id`.

- `is_issuing_hq` (boolean, optional)

  - True if this is the HQ issuing the order (typically the battalion).

- `notes` (string, optional)

  - Any clarifying text (“this is the reserve company”, etc.).

### 7.3 `grouping.relations[]` – UnitRelation

Describes command/support relationships.

Fields:

- `relation_id` (string, required)

  - Unique ID for this relation.

- `from_unit` (string, required)

  - `unit_id` of the unit being attached, supporting, etc.

- `to_unit` (string, required)

  - `unit_id` of the unit receiving that relationship.

- `relation_type` (string, required)

  - From `lexicon.relation_types` (e.g., `"attached"`, `"opcon"`, `"in_support_of"`).

- `description` (string, optional)

  - Free-text elaboration if needed.

**Cross-reference rules**:

- `from_unit` and `to_unit` must both exist in `grouping.units[].unit_id`.

---

## 8\. Locations

### 8.1 `locations`

- **Type**: array of objects (optional)

Each element is a **Location**:

Fields:

- `loc_id` (string, required)

  - Unique ID for this location or feature (e.g., `"LOC_KIGALI_N"`, `"LOC_RIVER_X"`).

- `name` (string, required)

  - Name as used in the order (town, hill name, etc.).

- `type` (string, optional)

  - From `lexicon.location_types` when possible (e.g., `"town"`, `"battle_position"`, `"bridge"`).

- `grid` (string, optional)

  - Grid reference or coordinates as given in the order.

- `description` (string, optional)

  - Additional description of what this location represents.

**Usage**:

- `control_measures.objectives[].loc_id` should refer to these.
- `tasks[].objective_refs[].loc_id` can also point here.

---

## 9\. Control Measures

Control measures are doctrinal “marks on the map”: objectives, phase lines, boundaries, etc.

### 9.1 `control_measures`

- **Type**: object (optional)

Fields (all optional arrays):

- `objectives` (array of `ObjectiveCM`)
- `phase_lines` (array of `PhaseLineCM`)
- `boundaries` (array of `BoundaryCM`)
- `other` (array of `GenericCM`)

#### 9.1.1 `objectives[]` – ObjectiveCM

Fields:

- `cm_id` (string, required)

  - Unique control measure ID (e.g., `"OBJ_ALPHA"`).

- `name` (string, required)

  - Objective name (e.g., `"OBJ ALPHA"`).

- `loc_id` (string, optional)

  - Reference to `locations[].loc_id` if there is a corresponding location.

- `description` (string, optional)

  - Additional details about what constitutes securing this objective.

#### 9.1.2 `phase_lines[]` – PhaseLineCM

Fields:

- `cm_id` (string, required)
- `name` (string, required)
- `description` (string, optional)

#### 9.1.3 `boundaries[]` – BoundaryCM

Fields:

- `cm_id` (string, required)
- `name` (string, required)
- `description` (string, optional)

#### 9.1.4 `other[]` – GenericCM

Fields:

- `cm_id` (string, required)
- `name` (string, required)
- `type` (string, optional, from `lexicon.control_measure_types` or free text)
- `description` (string, optional)

**Usage**:

- `tasks[].control_measures` can reference any `cm_id` defined here.
- `coordinating_instructions.control_measures_refs` can also reference them.

---

## 10\. Tasks

Tasks are the **core of the schema**: they encode what each unit must do.

### 10.1 `tasks`

- **Type**: array of `Task` objects (required, non-empty)

Each element is a **Task**.

### 10.2 `Task` fields

Fields:

- `task_id` (string, required)

  - Unique ID for this task (e.g., `"T1"`, `"T2a"`).

- `unit` (string, required)

  - `unit_id` of the unit assigned this task (from `grouping.units`).

- `supported_unit` (string, optional)

  - `unit_id` of the unit being supported, if this is a supporting role.

- `task_type` (string, optional)

  - From `lexicon.task_types` (e.g., `"main"`, `"shaping"`, `"reserve"`, `"be_prepared"`).

- `task_verb` (string, required)

  - From `lexicon.task_verbs` (e.g., `"capture"`, `"clear"`, `"defend"`, `"secure"`).
  - Represents the primary doctrinal action.

- `objective_refs` (array of `ObjectiveRef`, optional)

  - Structured references to objectives / locations.

- `location_refs` (array of strings, optional)

  - Direct list of `loc_id` if needed.

- `time` (`TimeSpec`, optional)

  - When this task is to be executed (if specified).

- `phase_id` (string, optional)

  - Link to `phases[].phase_id` if this task belongs to a specific phase.

- `conditions` (`TaskConditions`, optional)

  - Triggers, be-prepared flags, and end state.

- `purpose` (string, optional)

  - Why this task is being done (“in order to…”).

- `control_measures` (array of strings, optional)

  - List of `cm_id` from `control_measures` relevant to this task.

- `parent_id` (string, optional)

  - If this task is a sub-task of another, reference that task’s `task_id`.

- `notes` (string, optional)

  - Any explanatory notes.

#### 10.2.1 `ObjectiveRef`

Fields:

- `loc_id` (string, required)

  - Reference to `locations[].loc_id` or `control_measures.objectives[].cm_id` depending on convention.

- `description` (string, optional)

  - Clarifying description of what part of the location is meant (e.g., “north of town”, “east bank”).

#### 10.2.2 `TaskConditions`

Fields:

- `trigger` (string, optional)

  - Condition under which the task is executed (e.g., “on order of BN Cdr”, “on crossing PL RED”).

- `end_state` (string, optional)

  - Desired end state from this task.

- `on_order` (boolean, optional)

  - True if this is an “on order” task.

- `be_prepared` (boolean, optional)

  - True if this is a “be prepared to” task.

---

## 11\. TimeSpec (common type)

Used in `mission.when`, `phases[].time_window`, `tasks[].time`, etc.

### 11.1 `TimeSpec` fields

Fields:

- `kind` (string, required)

  - From `lexicon.time_kinds`:

    - `"absolute"` – fully specified time.
    - `"no_later_than"` – NLT T.
    - `"no_earlier_than"` – NET T.
    - `"window"` – start-end window.
    - `"phase_relative"` – tied to a phase or event.
    - `"on_or_after"` – not before T.
    - `"none"` – unspecified or permanent.

- `raw` (string, required)

  - Original textual expression from OPORD (e.g., `"H+90"`, `"NLT 041200H Jan 25"`).

- `start_iso` (string or null, optional)

  - ISO 8601 timestamp if a concrete start time can be derived, else null.

- `end_iso` (string or null, optional)

  - ISO 8601 timestamp if an end time can be derived, else null.

- `phase_ref` (string, optional)

  - `phase_id` to which this timing is tied, if relevant.

---

## 12\. Fires

### 12.1 `fires`

- **Type**: object (optional)

Fields:

- `concept` (string, optional)

  - Overall fire support concept.

- `priorities` (string, optional)

  - Priority of fires by unit / phase.

- `fire_support_units` (string, optional)

  - Text summary of which units provide fire support.

- `tasks` (string, optional)

  - Any fire-specific tasks if not already captured in `tasks[]`.

---

## 13\. Sustainment

### 13.1 `sustainment`

- **Type**: object (optional)

Fields:

- `logistics` (string, optional)

  - Supply, ammunition, transport, maintenance details.

- `medical` (string, optional)

  - Casualty evacuation, medical support.

- `personnel` (string, optional)

  - Replacements, manning.

- `other` (string, optional)

  - Any other sustainment information.

---

## 14\. Command and Signal

### 14.1 `command_and_signal`

- **Type**: object (optional)

Fields:

- `command` (string, optional)

  - Command relationships, location of commander, succession of command.

- `signal` (string, optional)

  - Communications plan, net structure, callsigns, frequencies (in narrative).

---

## 15\. Coordinating Instructions

### 15.1 `coordinating_instructions`

- **Type**: object (optional)

Fields:

- `general` (string, optional)

  - General instructions applicable to two or more units (timings, movement priorities, rules of engagement).

- `control_measures_refs` (array of strings, optional)

  - List of `cm_id` referenced in this section.

- `timelines` (array of objects, optional)

  - Each entry could contain `description` (string) + `time` (`TimeSpec`).

---

## 16\. Annotations

Use this for any extra information helpful for debugging / traceability, but not required for execution.

### 16.1 `annotations`

- **Type**: object (optional)

Fields:

- `source_doc` (string, optional)

  - Name / ID of the original document file (e.g., `"OO33_unprotected.doc"`).

- `source_pages` (string, optional)

  - Page range or other reference to original doc.

- `comments` (string, optional)

  - Any notes for human reviewers.

_(We deliberately do not specify a hard span model here to keep the schema simpler; span-level alignment can be handled in separate experimental structures if needed.)_

---

## 17\. Summary of cross-field rules

To keep the JSON consistent:

1.  **ID uniqueness**

    - `grouping.units[].unit_id` must be unique.
    - `tasks[].task_id`, `locations[].loc_id`, `phases[].phase_id`, `control_measures.*[].cm_id`, `grouping.relations[].relation_id` must each be unique in their arrays.

2.  **References must resolve**

    - `tasks[].unit` and `tasks[].supported_unit` must refer to existing `grouping.units[].unit_id`.
    - `tasks[].phase_id` must refer to `phases[].phase_id` if non-empty.
    - `tasks[].objective_refs[].loc_id` must refer to either a `locations[].loc_id` or an objective/control measure as defined by your convention.
    - `tasks[].control_measures[]` and `coordinating_instructions.control_measures_refs[]` must refer to `control_measures.*[].cm_id`.
    - `grouping.relations[].from_unit` and `to_unit` must match units in `grouping.units`.

3.  **Controlled fields must use lexicon**

    - `echelon`, `unit_type`, `task_verb`, `task_type`, `relation_type`, `time.kind`, `locations[].type`, `control_measures.other[].type` should use values from the doctrine lexicon.

4.  **Minimal completeness**

    - `tasks` must not be empty; at least the main tasks of subordinate units must be represented.
    - `mission.raw_text` must always be filled with the mission statement.

---

This `schema_reference.md` is the **authoritative description** of the battalion OPORD JSON structure.

- The **lexicon** file defines allowed values for controlled fields.
- The **conversion guide** will describe how to extract and map OPORD text into this structure, step by step.
