# CAPTURE Command Extraction Rules

## Purpose

These rules govern the extraction of doctrinal military capture commands into structured JSON representations.

The extraction system must preserve doctrinal meaning while avoiding inference or hallucination.

---

# 1. Command Identification

A command SHALL be classified as a `CAPTURE` command if the primary action expresses the intent to seize, secure, occupy, overrun, or take control of an objective.

These action verbs are not exhaustive in nature but give direction.

## Valid Capture Verbs

Examples include:

* capture
* captures
* seize
* secures
* occupy
* take
* take control of
* overrun

The extracted **action** field SHALL always contain:

```text
CAPTURE
```

---

# 2. Required Fields

The following fields are REQUIRED in every extracted CAPTURE command object.

## unit

The military unit performing the capture.

### Rules

* Extract the full doctrinal unit designation exactly as written.
* Preserve capitalization and abbreviations.
* Do not normalize unit names.
* Do not infer omitted units.
* Do not include officers' names with units. For example, if the command states *Easy Company headed by Lieutenant Kamal*, extract only **Easy Company**.

### Examples

* Alpha Company
* 12 Infantry Battalion
* Charlie Coy
* 2/A/75 Rangers

---

## action

The action assigned to the unit.

### Rules

* The extracted `action` field SHALL always contain **CAPTURE**.

---

## objective

The primary objective to be captured.

### Rules

* Extract only the objective name.
* Do not include words such as *capture*, *to include*, or *including*.
* Preserve doctrinal capitalization exactly.

### Examples

* Kigali
* Objective Iron
* Hill 402
* Bridge Alpha

If no objective exists:

* Set `objective` to `null`.

---

# 3. Optional Fields

Optional fields SHALL be extracted only if explicitly present.

---

## attached_troops

Supporting troops attached to the capturing unit.

### Rules

* Extract only if explicitly stated.
* Preserve wording exactly.

### Examples

* attached troops
* attached engineer platoon
* attached reconnaissance troop

If absent:

* Set to `null`.

---

## sub_objectives

Objectives included within the primary objective.

### Indicators

* to include
* including
* comprising

### Rules

* Extract each listed objective individually.
* Return them as an array.
* Preserve capitalization exactly.

### Examples

* Kigali North
* Kigali East
* Kigali West

If absent :

* Set to `[]`.
please do not add any unnecessary information do not make up objectives .n

---

## forming_up_point

Forming Up Point (FUP) before the capture operation.

### Rules

* Extract only if explicitly stated.
* Preserve coordinates exactly.
* Do not infer a FUP.

### Examples

* Grid 38SMB448821
* Grid 43.5633 N, 76.2321 E

If absent:

* Set to `null`.

---

## location

General operational area where the capture occurs.

### Rules

* Used only when a broader operational area is specified separately from the objective.
* Do not duplicate the objective.

### Examples

* AO EAST
* Sector Bravo

If absent:

* Set to `null`.

---

## start_time

Time at which the capture operation begins.

### Indicators

* at
* commencing
* beginning
* H-Hour

### Examples

* 0600Z
* H-Hour

Preserve formatting exactly.

If absent:

* Set to `null`.

---

## end_time

Required completion time for the capture.

### Indicators

* BY
* EBNLT
* NLT
* before

### Examples

* BY 0300 hrs 11 Feb 25
* EBNLT 0430 hrs 14 Mar 25

Preserve formatting exactly.

If absent:

* Set to `null`.

---

## phase

Operational phase associated with the capture.

### Indicators

* Phase
* Phase 1
* Phase 2

### Examples

* Phase 1
* Phase 2
* Phases 1 and 2

If absent:

* Set to `null`.

---

## purpose

Commander's intent for the capture.

### Indicators

* to
* in order to
* for the purpose of

### Examples

* to establish passage south of the canal
* to secure the eastern flank
* to deny enemy observation

### Rules

* Summarize the explicitly stated purpose in one concise sentence.
* Do not infer purpose.

If absent:

* Set to `null`.

---

## conditions

Conditions governing execution of the capture.

### Rules

* Summarize the explicitly stated conditions in no more than one sentence (20–30 words).
* Do not infer conditions.

### Examples

* Capture commences after passage south of the canal is established.
* Capture follows completion of the engineer breach.

If absent:

* Set to `null`.

---

# 4. Extraction Constraints

## No Inference Rule

The extraction engine SHALL NOT:

* invent units
* invent objectives
* invent attached troops
* invent Forming Up Points
* invent coordinates
* invent timings
* invent phases
* invent operational areas
* infer unstated objectives

Only explicitly stated information may be extracted.

Purpose and conditions may only summarize explicitly stated text.

---

## Preservation Rule

The extraction engine SHALL preserve:

* capitalization
* abbreviations
* doctrinal terminology
* coordinate formatting
* punctuation inside military designators
* objective names exactly as written
* original military time formatting
