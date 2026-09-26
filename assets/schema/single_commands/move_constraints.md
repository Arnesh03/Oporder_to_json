# MOVE Command Extraction Rules

## Purpose

These rules govern the extraction of doctrinal military movement commands into structured JSON representations.

The extraction system must preserve doctrinal meaning while avoiding inference or hallucination.

---

# 1. Command Identification

A command SHALL be classified as a `MOVE` command if the primary action expresses movement, relocation, maneuver, displacement, transit, or redeployment of a military unit or element.This action verbs are not exhaustive in nature but gives direction 

## Valid Movement Verbs

Examples include:

- move
- moves
- advance
- proceed
- relocate
- deploy
- redeploy
- withdraw
- displace
- transit
- maneuver
- convoy
- march

The extracted `action` field SHALL write MOVE action only.

---

# 2. Required Fields

The following fields are REQUIRED in every extracted MOVE command object.

## unit

The military unit performing the movement.

### Rules

- Extract the full doctrinal unit designation exactly as written.
- Preserve capitalization and abbreviations.
- Do not normalize unit names.
- Do not infer omitted units.
- Do not include officers name with units that is it should not include extraction like Easy company headed by lieutenant Kamal but simply Easy Company 

### Examples

- "Alpha Company"
- "1st Brigade Combat Team"
- "Charlie Coy"
- "2/A/75 Rangers"



---

## action

The movement verb initiating the command This verb gives intention of movement .

### Rules


- Do not convert verbs into canonical forms unless normalization is explicitly requested.

### Examples

- "moves"
- "advance"
- "relocates"
The extracted `action` field SHALL write either of moves ,advances or relocates action only action only.


---

## to

Destination or target movement location.

### Rules

- Must represent the intended destination of the movement.
- Preserve coordinates and doctrinal naming exactly.
- Do not Extract the complete location phrase extract only location .
- if destination seems to be in alphanumeric or only alphabetic convert it into numerical for example phrases like forty three point five six three three degree north or for example phrases like forty three point five six three three  north should be converted to 43.5633 N additional words like Grid etc can be used.
### Examples

- "FOB Falcon"
- "OBJ BRONZE"
- "Grid 38SMB448821"
- "Assembly Area Viking"

If no destination exists:
- set `to` to `null`

---

# 3. Optional Fields

Optional fields SHALL be extracted only if explicitly present.

---

## from

Origin or starting location if not present explicitly in command write current location.

### Rules

- Extract only explicitly stated origin locations.
- Do not infer current position.

### Indicators

- from
- out of
- departing
- leaves

### Examples

- "from Camp Redstone"
- "departing AA Viking"

If absent:
- set to `current Location`

---

## location

General operational area or movement region.

### Rules

- Used only when a broader operational area is specified separately from destination.
- Do not duplicate `to`.

### Examples

- "in AO EAST"
- "within Sector Bravo"

If absent:
- set to `null`

---

## route

Assigned movement route this words give additionaly routing logic .

### Indicators

- via
- along
- using
- on MSR

### Examples

- "via Route RED"
- "along MSR TEXAS"

If absent:
- set to `null`

---

## start_time

Movement initiation time.

### Indicators

- at
- SP
- LD
- beginning
- commencing

### Examples

- "0600Z"
- "061500ZMAY26"

Preserve original formatting exactly.

If absent:
- set to `null`

---

## end_time

Required completion or arrival time.

### Indicators

- NLT
- by
- before

### Examples

- "NLT 1800Z"
- "before sunrise"

If absent:
- set to `null`

---

## purpose

Commander intent or movement purpose.

### Indicators

- in order to
- to
- for the purpose of

### Examples

- "to establish combat power"
- "in order to secure OBJ IRON"

If absent:
- set to `null`

---
## Condition 
- This field will summarise the conditions under which movement occur of not more than one sentence 20-30 words if cannot infer it set it to null

# 4. Extraction Constraints

## No Inference Rule

The extraction engine SHALL NOT:
- invent units
- invent routes
- invent coordinates
- invent operational areas
- infer unstated destinations
- infer unstated timings
- in case of conditions and purpose it should summerise the consition and purpose 

Only explicitly stated information may be extracted.

---

## Preservation Rule

The extraction engine SHALL preserve:
- capitalization
- abbreviations
- doctrinal terminology
- coordinate formatting
- punctuation inside military designators

