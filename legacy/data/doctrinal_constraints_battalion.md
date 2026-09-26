# Doctrinal Constraints – Battalion Level OPORD to JSON

This document explains how to interpret a **battalion-level Operation Order (OPORD)** and how to convert its content into a **structured JSON representation of tasks**.

The goal is:

- To read the natural-language OPORD.
- To identify all **tasks** assigned to sub-units of the battalion.
- To represent each task as a **task frame** in JSON, using a consistent schema.

This file is meant to be _read by an LLM_ and _retrieved via RAG_ to guide the conversion.

---

## 1. Echelons and Units

### 1.1 Echelon hierarchy (overview)

Typical echelons (from higher to lower):

- **Corps**
- **Division**
- **Brigade**
- **Battalion**
- **Company** (often abbreviated as Coy)
- **Platoon**
- **Section / Detachment / Team**

In this system:

- The **battalion** is the main subject of the OPORD.
- The OPORD assigns tasks mainly to **subordinate companies and platoons**.
- Higher echelons (division, brigade) provide **context and intent**, but the tasks we encode into JSON are usually at **company / platoon level** within the battalion.

### 1.2 Unit naming conventions

Common patterns in text:

- `12 Infantry Battalion` → battalion unit.
- `A Company`, `B Company`, `C Company`, `D Company` → sub-units.
- `A Coy`, `B Coy` → same as above, abbreviated.
- `Commando Platoon`, `ATGM Det`, `Engineer Det`, etc. → specialized sub-units.

For JSON:

- Use a consistent snake/camel-like identifier for `unit`, e.g.:
  - `"12_Inf_Bn"`
  - `"A_Coy"`, `"B_Coy"`, `"C_Coy"`, `"D_Coy"`
  - `"Commando_Platoon"`
  - `"ATGM_Det"`
  - `"Engineer_Det"`

If the text uses slightly different phrasing (`A Company`, `A Coy`), normalize to a single canonical value (e.g. always `"A_Coy"`).

---

## 2. Task Frame Structure (JSON Representation)

Each identified task in the OPORD should be represented as a **task frame** — a JSON object with specific fields.

At minimum, every task must have:

- `unit` – which sub-unit is responsible.
- `action` – the doctrinal verb (e.g. `capture`, `act_as_reserve`).
- `objective` – what is being acted upon (place / enemy / infrastructure).
- `location` – where the task is carried out (can be same as objective if location is embedded in objective).
- `time` – when the task is to be done (or time constraints).

Additional helpful fields (if information is available):

- `purpose` – why the task is being done (e.g. “to secure crossing”, “to block enemy withdrawal”).
- `phase` – which operation phase the task belongs to (e.g. `preliminary`, `phase_1`, `phase_2`).
- `contingency_type` – special type such as `reserve`, `be_prepared`, etc.
- `supporting_unit` – if explicitly mentioned (artillery, engineers, etc.)
- `remarks` – any additional relevant detail that doesn’t fit other fields.

### 2.1 Basic JSON task example

A single task frame has this general pattern:

```json
{
  "unit": "A_Coy",
  "action": "capture",
  "objective": "KIGALI NORTH",
  "location": "KIGALI NORTH",
  "time": {
    "by": "0100 hrs 11 Feb 25",
    "phase": "phase_1"
  },
  "purpose": "to secure northern approaches to KIGALI",
  "contingency_type": null
}
```

### Notes

- If **purpose** is not stated, set it to `null` or omit the field.
- If **time** is not stated, set it to `null` or omit the field.
- If the **objective** already implies the **location**, you may set `location` to `null` or omit it.

## 3. Doctrinal Actions (Verbs) and Synonyms

The `action` field should use a **controlled vocabulary** of doctrinal verbs.  
Natural language in OPORDs can vary widely, so map synonyms to these standard verbs.

---

### 3.1 Core Actions

Below are representative doctrinal verbs and their meanings.

---

#### **capture**

**Meaning:** Seize and hold an objective (e.g., enemy position, town, feature).  
**Synonyms:** “capture”, “take”, “seize” → `capture`

---

#### **secure**

**Meaning:** Ensure the area is free of enemy influence and safe for own forces.  
**Synonyms:** “secure”, “make secure” → `secure`

---

#### **establish_roadblock**

**Meaning:** Create a blocking position on a route to control or stop movement.  
**Synonyms:** “establish roadblock”, “set up roadblock”, “block road at” → `establish_roadblock`

---

#### **demolish_bridge**

**Meaning:** Destroy a bridge to deny enemy movement.  
**Synonyms:** “demolish bridge”, “destroy bridge” → `demolish_bridge`

---

#### **occupy_defensive_position**

**Meaning:** Take up and hold a prepared or designated defensive position.  
**Synonyms:** “occupy defenses”, “take up defensive positions” → `occupy_defensive_position`

---

#### **act_as_reserve**

**Meaning:** Be held in reserve to reinforce or exploit as required.  
**Synonyms:** “act as reserve”, “remain in reserve” → `act_as_reserve`

---

#### **be_prepared_to_capture**

**Meaning:** Contingency task requiring readiness to capture an objective if ordered.  
**Synonyms:** “be prepared to capture X”, “BPT take X” → `be_prepared_to_capture`

---

#### **screen**

**Meaning:** Provide early warning, observation, or cover for the main force.

---

#### **support_by_fire**

**Meaning:** Provide fire support from a specific location.

---

You may extend this set later, but keep the vocabulary **compact and consistent**.

---

### 3.2 Synonym Mapping Guidelines

When interpreting OPORD text, map natural-language verbs to doctrinal verbs.

Examples:

- “A Company will **take** KIGALI NORTH” → `action: "capture"`
- “C Company will **remain as reserve**” →  
  `action: "act_as_reserve"`, `contingency_type: "reserve"`
- “B Company will **destroy** the bridge at X” →  
  `action: "demolish_bridge"`, `objective: "Bridge at X"`

**Avoid inventing new verbs.**  
Always map to the closest doctrinal verb in the controlled vocabulary.

---

## 4. Time and Phases Representation

### 4.1 Time Expressions in Text

Typical time expressions include:

- “by 0100 hrs 11 Feb 25”
- “not later than H+2 hours”
- “from H-hour”
- “with effect from first light”
- “EBNLT” (Earliest By Not Later Than)

### 4.2 JSON Representation of Time

Use a structured JSON object for representing time.  
Example:

```json
"time": {
  "by": "0100 hrs 11 Feb 25",
  "phase": "phase_1"
}
```

You may also encounter other patterns:

### Time Window

```json
"time": {
  "window": {
    "start": "H+1",
    "end": "H+3"
  },
  "phase": "phase_2"
}
```

### Relative Times

```json
"time": {
  "not_before": "H-hour",
  "not_later_than": "H+2"
}
```

### Important

- **Do not change** the actual time content from the OPORD.
- You may standardize key names (`by`, `not_before`, `not_later_than`, `window`, `phase`),  
  but always keep the **text values exactly as written** in the OPORD.

---

## 4.3 Phases

Battalion operations are typically divided into phases, such as:

- **preliminary** – actions before the main assault (e.g., commando raids, bridge demolitions)
- **phase_1** – first phase of the main operation
- **phase_2** – subsequent or exploitation phases

Phase information may be represented in one of two ways:

1. Inside the `time` object → `time.phase` (recommended)
2. As a separate `phase` field at the task level (optional for later)

#### Example

```json
"time": {
  "by": "0100 hrs 11 Feb 25",
  "phase": "phase_1"
}

```

## 5. Grouping and Attachments (High-Level)

Battalion OPORDs often specify **grouping** and **attachments**, such as:

- Which companies are under command
- Which specialized detachments (Engineers, ATGMs, Artillery Observers) are attached to which company
- Which units are designated as reserve

### Guidelines

- Grouping and attachments may be represented later in **separate JSON structures** (e.g., a `grouping` array).  
  For **v1**, focus primarily on **tasks**.
- If a task clearly involves an attached unit — for example:  
  _“A Coy with one Engineer Det attached will capture…”_  
  then:
  - Represent the main task under `"unit": "A_Coy"`
  - Optionally record attached units in `remarks` or a future `attached_units` field
- Keep grouping logic **simple** and focus on task frames for initial versions.

---

## 6. Extraction Rules for OPORD → JSON

When converting OPORD text into structured JSON, follow these rules:

### 6.1 Do Not Invent Tasks

- Only create tasks that are **explicitly** stated or **clearly implied** in the OPORD.

### 6.2 Do Not Alter Factual Content

- Times, place names, unit names, and objectives must match the OPORD exactly.
- Formatting may be normalized (e.g., “KIGALI North” → “KIGALI NORTH”) but **meaning must not change**.

### 6.3 Map Verbs to Doctrinal Actions

- Use the doctrinal verbs defined in **Section 3**.
- Map natural-language synonyms to these actions.

### 6.4 One Logical Task → One JSON Object

- If a single sentence contains multiple tasks for different units, create **multiple** JSON objects.

### 6.5 Be Conservative With Purpose

- Only fill the `purpose` field if the OPORD text provides clear justification (e.g., “to block enemy retreat”).

### 6.6 Handle Missing Information Gracefully

- If **location**, **purpose**, or **time** are not specified:
  - Set them to `null` **or** omit the field.
- Never guess or fabricate information.

### 6.7 Focus on the Execution Section

- Main tasks come from **MISSION** and **EXECUTION**.
- Administrative, logistical, or signal instructions are **lower priority** for task frames in v1.
