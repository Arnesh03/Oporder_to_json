# Battalion Doctrine Lexicon Reference (v2)

This document explains the **controlled vocabularies** (lexicon) used by the battalion OPORD JSON schema.

It tells you:

- **What each value means** (in simple terms).
- **When to choose which value** when converting OPORD text to JSON.
- **What to do** when the OPORD uses a word that is not in the lexicon.

It is meant to be used together with:

- `schema_reference.md` – which defines the JSON structure.
- `conversion_guide_battalion.md` – which explains the step-by-step conversion process.

---

## 0\. How to use this lexicon (for models and humans)

When you convert OPORD text into JSON:

1.  **Find the right field** in the schema (e.g., `task_verb`, `unit_type`, `time.kind`).
2.  **Look up that field here** and pick the closest value from the allowed list.
3.  If the OPORD word is slightly different (e.g. “take” instead of “capture”), map it to the **closest doctrinal term** (e.g. `"capture"`).
4.  If you truly cannot map it to anything reasonable, leave the field empty or use a **generic safe choice** (described below), rather than inventing a new random label.

Whenever this document lists “Allowed values: \[ … \]”, you should use **exactly those strings** in JSON.

---

## 1\. Echelons

**Field(s):**

- `root.echelon`
- `grouping.units[].echelon`

**Allowed values** (for our schema):

```text
army
corps
division
brigade
regiment
battalion
squadron
company
battery
troop
platoon
section
detachment
team
```

### Meanings and usage

- **army** – Highest field echelon in the land force. Rare in battalion OPORDs.
- **corps** – Operational-level HQ above division.
- **division** – Major tactical formation controlling multiple brigades.
- **brigade** – HQ above battalion; the usual higher HQ issuing orders to a battalion.
- **regiment** – Alternative to brigade in some organizations.
- **battalion** – Our primary echelon; the unit issuing this OPORD.
- **squadron** – Cavalry / armored battalion equivalent (in some armies).
- **company** – Sub-unit below battalion (A Company, B Company, etc.).
- **battery** – Artillery company-equivalent (e.g., “A Battery”).
- **troop** – Cavalry company-equivalent (e.g., “A Troop”).
- **platoon** – Sub-unit of a company (e.g., “Anti-Tank Platoon”).
- **section** – Smaller grouping, often 2–3 squads or teams.
- **detachment** – Temporary grouping detached from a parent unit.
- **team** – Very small unit (fire team, demolition team, etc.).

### Choosing the right echelon

- Use the echelon that matches **how the OPORD describes the unit** (“A Company” → `company`; “ATGM Det” → `detachment`).
- If you are unsure, choose the **closest higher-level echelon** rather than inventing a new one.

---

## 2\. Unit Types

**Field:**

- `grouping.units[].unit_type`

This is a **semantic type** describing what the unit essentially is (infantry company, ATGM detachment, etc.).

**Current allowed values** (can grow over time):

```text
InfantryBattalion
InfantryCompany
SupportCompany
CommandoPlatoon
SurveillancePlatoon
AntitankPlatoon
BFSRDetachment
ATGMDetachment
EngineerDetachment
ArtilleryBattalion
ArtilleryFOOTeam
ReconPlatoon
MortarPlatoon
SignalPlatoon
MedicalPlatoon
LogisticsCompany
TankCompany
```

### Meanings

- **InfantryBattalion** – A battalion organized around infantry (foot or mechanized).
- **InfantryCompany** – A company of infantry.
- **SupportCompany** – Company providing support (logistics, heavy weapons, etc.).
- **CommandoPlatoon** – Special forces / commando-type platoon used for raids, infiltration.
- **SurveillancePlatoon** – Platoon for surveillance, observation, and reconnaissance sensors.
- **AntitankPlatoon** – Platoon specialized in anti-tank role (AT weapons).
- **BFSRDetachment** – Battlefield Surveillance Radar detachment.
- **ATGMDetachment** – Anti-Tank Guided Missile detachment.
- **EngineerDetachment** – Engineers specializing in mobility / countermobility (mines, obstacles, bridges).
- **ArtilleryBattalion** – Artillery battalion providing indirect fire.
- **ArtilleryFOOTeam** – Forward Observer (FOO) team attached for artillery fire direction.
- **ReconPlatoon** – Platoon specialized in reconnaissance.
- **MortarPlatoon** – Platoon operating mortars (usually organic indirect fire).
- **SignalPlatoon** – Platoon responsible for communications.
- **MedicalPlatoon** – Platoon handling medical support and casualty evacuation.
- **LogisticsCompany** – Company handling supply, transport, maintenance.
- **TankCompany** – Company of tanks (armored).

### When in doubt

- If the OPORD says “A Company” and context shows it is an infantry company → `InfantryCompany`.
- If a unit’s role is unclear, you may leave `unit_type` empty or choose a **reasonable best guess** (e.g., `InfantryCompany` for “A Coy” in an infantry battalion).

---

## 3\. Task Verbs

**Field:**

- `tasks[].task_verb`

This is the **doctrinal tactical verb** representing **what** the unit must do.

**Allowed values** (current set):

```text
attack
defend
secure
seize
capture
clear
hold
occupy
block
delay
screen
guard
cover
relief_in_place
withdraw
exploit
pursue
isolate
interdict
fix
destroy
neutralize
support_by_fire
provide_fire_support
establish_roadblock
demolish
infiltrate
induct
detach
act_as_reserve
reconnoiter
observe
engage
reinforce
secure_bridgehead
establish_blocking_position
conduct_counterattack
occupy_defensive_position
```

### Meaning and usage of each verb

Below are simple definitions and selection rules. Many are doctrinally overlapping; choose the **closest**.

- **attack**

  - Conduct offensive action to defeat enemy forces.
  - Use when the OPORD uses general words like “attack” without more precise verb, and the focus is **fighting enemy forces**, not specifically taking terrain.

- **defend**

  - Prevent the enemy from taking a location or achieving an effect; maintain control over an area.
  - Use when the unit is told to **hold against enemy attack**.

- **secure**

  - Gain and maintain control of an area or point to prevent its destruction or enemy use.
  - Use when the order says “secure X” and the main purpose is to **control and protect** an area, not necessarily clear every enemy.

- **seize**

  - Take possession of a terrain feature or facility by force.
  - Very similar to `capture`; often used for **key terrain** or facilities.

- **capture**

  - Take control of a town, locality, or specific objective from the enemy.
  - Use when the OPORD says “capture the town”, “capture Obj ALPHA”, etc.

- **clear**

  - Remove all enemy forces from an area (thorough fighting, house-to-house, trenches).
  - Use when the focus is on **eliminating enemy presence within an area**, not just holding it.

- **hold**

  - Retain a location under friendly control regardless of enemy action.
  - Similar to `defend`, often used for **after-seizure** tasks (“capture and hold”).

- **occupy**

  - Move into a position and take up defensive/offensive posture there (often without significant enemy contact).
  - Use when the focus is simply to **man** or take up a position (“occupy BP RED”).

- **block**

  - Deny the enemy access to a route or area by fire, obstacles, and maneuver.
  - Use when the task is to prevent enemy movement through a specific corridor/axis.

- **delay**

  - Slow the enemy’s advance while trading space for time.
  - Use when the unit must **trade space for time** without decisively holding ground.

- **screen**

  - Observe, identify, and report enemy activity; fight only to gain time or space.
  - Use for security forces providing **early warning** with minimal decisive engagement.

- **guard**

  - Protect the main body by fighting to gain time, but not becoming decisively engaged.
  - Stronger than `screen`, more willingness to fight.

- **cover**

  - Protect the main force by **fighting as necessary** to prevent enemy observation and direct fire.
  - Strongest of the three (screen/guard/cover) in terms of combat involvement.

- **relief_in_place**

  - Replace one unit in a defensive position with another unit.
  - Use when the order describes one unit taking over another’s positions.

- **withdraw**

  - Pull back forces away from the enemy, usually under pressure or threat.
  - Use when the unit must leave its position or area.

- **exploit**

  - Follow a successful attack to **take advantage of enemy collapse** and expand gains.
  - Use for follow-on offensive tasks after initial success.

- **pursue**

  - Follow a fleeing enemy to prevent reorganization and destroy remnants.
  - Use if the text says continuing pressure on retreating enemy.

- **isolate**

  - Cut off an enemy from support and reinforcement (physically or by fire).
  - Use when the task is to **prevent enemy movement or support** into an area.

- **interdict**

  - Prevent or disrupt enemy use of an area or route by fire or other means.
  - Use when the focus is **denying movement** more than occupying terrain.

- **fix**

  - Prevent the enemy from moving part of its forces by engaging them or threatening them.
  - Use when the task is to **hold the enemy in place** so another unit can act.

- **destroy**

  - Render an enemy force combat-ineffective.
  - Use when the OPORD clearly wants enemy forces **eliminated as a fighting force**.

- **neutralize**

  - Render enemy personnel or material incapable of interfering with a mission.
  - Less absolute than `destroy`; often by fire or other effects.

- **support_by_fire**

  - Provide direct or indirect fire support from a position to help another maneuver element.
  - Use when a unit is explicitly instructed to “support by fire”.

- **provide_fire_support**

  - General provision of indirect fire (artillery, mortars) in support of another unit.
  - Use for fire units’ tasks.

- **establish_roadblock**

  - Create a physical and fire obstacle to block enemy movement along a road/route.
  - Use when the order says “establish roadblock”, “set up blocking position on road”.

- **demolish**

  - Destroy bridges, obstacles, or other structures using demolitions.
  - Use for engineer demolition tasks.

- **infiltrate**

  - Move through or around enemy positions in a stealthy manner.
  - Use when the OPORD mentions infiltration, silent movement behind lines, etc.

- **induct**

  - Bring forces into the area of operations or into new positions (e.g., “induct ATGM dets into positions”).
  - Use when the text says induct / deploy into positions for future tasks.

- **detach**

  - Separate a sub-unit from its parent and assign it elsewhere.
  - Often appears as a grouping action; if used as a primary task for a unit, this verb can apply.

- **act_as_reserve**

  - Remain prepared to respond as reserve for other units.
  - Use when a unit’s role is specifically to be **battalion reserve**.

- **reconnoiter**

  - Conduct reconnaissance of an area, route, or objective.
  - Use when the task is to **gather information** before other operations.

- **observe**

  - Watch an area or route to provide information on enemy movement.
  - Use when the task is simply to “observe” or “keep under observation”.

- **engage**

  - Fire on enemy forces under certain conditions.
  - Use when a unit is tasked to “engage on contact” or similar.

- **reinforce**

  - Strengthen another unit by adding combat power.
  - Use when specifically directed to “reinforce A Coy” etc.

- **secure_bridgehead**

  - Establish and hold a secure area on the enemy side of a river or obstacle.
  - Use for crossing operations establishing a bridgehead.

- **establish_blocking_position**

  - Set up a position designed to block enemy movement along a route or into an area.
  - Use when the text calls for a blocking position.

- **conduct_counterattack**

  - Launch an attack in response to an enemy attack to regain ground or seize initiative.
  - Use when the unit is explicitly assigned counterattack tasks.

- **occupy_defensive_position**

  - Move into and prepare a defensive position (often without immediate enemy contact).
  - Use when the main action is to **take up defense** in a specified position.

### General selection rules

- Only pick **one primary verb** per task entry, even if the sentence uses multiple (“attack and capture” → choose `capture` if the main focus is taking terrain).
- Prefer **doctrinal verbs** over vague words (“do operations”, “take measures”).
- If the OPORD uses a totally non-doctrinal verb, choose the doctrinal term that best matches the intent.

---

## 4\. Task Types

**Field:**

- `tasks[].task_type`

**Allowed values:**

```text
main
shaping
preliminary
reserve
security
reconnaissance
contingency
be_prepared
```

### Meanings

- **main** – Main effort task of a unit, directly achieving the mission objective.
- **shaping** – Tasks that create conditions for the main effort (fixing, isolating, supporting by fire).
- **preliminary** – Preparation tasks before main operations (infiltration, occupation of FUP, induction of units).
- **reserve** – Tasks for units designated as reserve (“act as reserve”).
- **security** – Tasks focused on protection / early warning (screen, guard, cover).
- **reconnaissance** – Tasks explicitly for recon/observation (`reconnoiter`, `observe`).
- **contingency** – Tasks that only execute under certain contingency conditions.
- **be_prepared** – “Be prepared to…” tasks, usually plus `conditions.be_prepared = true`.

### Choosing task_type

- If the unit is the **main attacking or capturing** unit for the objective → `main`.
- If the unit’s actions mainly enable others (fixing, isolating, support) → `shaping`.
- Use `preliminary` for clearly **preparatory** actions (induction, occupying FUP).
- For explicit “reserve” roles → `reserve`.
- For screen/guard/cover tasks → `security`.
- For recon tasks → `reconnaissance`.
- For “on order” or “if enemy does X…” → often `contingency` or `be_prepared` (and set `conditions.be_prepared` or a `trigger`).

---

## 5\. Relation Types

**Field:**

- `grouping.relations[].relation_type`

**Allowed values:**

```text
organic
attached
opcon
in_support_of
under_command
direct_support
general_support
```

### Meanings

- **organic** – Unit is permanently part of the formation (default, often implicit).
- **attached** – Temporarily placed under another unit’s control, but not permanent.
- **opcon** – Operational Control; more flexible control than attached, often at higher echelons.
- **in_support_of** – Provides support to another unit but maintains its own command.
- **under_command** – More generic “under command of” relationship.
- **direct_support** – Provides dedicated support (often fires or engineers) to a specific unit.
- **general_support** – Provides broad support to the formation without being tied to one unit.

### Selection rules

- Use the most explicit term from the OPORD (“attached”, “under command”, “in support of”).
- If not clearly specified, leave relation_type empty or use a safe generic like `under_command`.

---

## 6\. Time Kinds

**Field:**

- `TimeSpec.kind` (e.g., in `tasks[].time.kind`, `phases[].time_window.kind`, `mission.when.kind`)

**Allowed values:**

```text
absolute
no_later_than
no_earlier_than
window
phase_relative
on_or_after
none
```

### Meanings

- **absolute** – A specific stated time (e.g., “041200H Jan 25”).
- **no_later_than** – “NLT T”; must be completed before that time.
- **no_earlier_than** – “NET T”; must not start before that time.
- **window** – A start–end time window (“between 041200H and 041800H”).
- **phase_relative** – Timing tied to a phase or event (“during Phase 2”, “on crossing PL RED”).
- **on_or_after** – Not before a given time; may be any time after (“on or after 041200H”).
- **none** – No specific time constraint is stated (default when timing not specified).

### Selection rules

- If the OPORD states **one precise time** → `absolute`.
- If it says “NLT T” → `no_later_than`.
- If it gives a range → `window`.
- If timing is clearly tied to a **phase** or condition (“after completion of Phase 1”) → `phase_relative`.
- If the order gives no timing at all → `none`.

---

## 7\. Location Types

**Field:**

- `locations[].type`

**Allowed values:**

```text
town
city
village
battle_position
bridge
crossroad
river
canal
ridge
hill
plateau
road_junction
projection_area
assembly_area
phase_line
objective
fortified_locality
```

### Meanings

- **town / city / village** – Built-up area of different scales.
- **battle_position** – Prepared defensive position or area.
- **bridge** – Bridge over a river, canal, etc.
- **crossroad / road_junction** – Road intersection.
- **river / canal** – Water obstacles.
- **ridge / hill / plateau** – Elevated terrain features.
- **projection_area** – Area from which units project into new positions (used in some OPORDs).
- **assembly_area** – Area where units assemble before operations.
- **phase_line** – Line controlling maneuver between phases.
- **objective** – Named objective if treated as a location entry.
- **fortified_locality** – Strongly prepared defensive location.

### Selection rules

- Choose the **simplest, most obvious type**: a named town → `town`, a named bridge → `bridge`.
- If a location’s nature is unclear, leave `type` empty or use a safe generic like `objective`.

---

## 8\. Control Measure Types

**Field:**

- `control_measures.other[].type` (and indirectly for meaning of `objectives[]`, `phase_lines[]`, `boundaries[]`).

**Allowed values:**

```text
objective
boundary
phase_line
axis_of_advance
attack_position
assembly_area
line_of_departure
limit_of_advance
checkpoint
release_point
battle_position
engagement_area
```

### Meanings

- **objective** – Named objective (OBJ ALPHA) to be seized/secured.
- **boundary** – Line dividing responsibilities between units.
- **phase_line** – Line used to control progression of the operation (PL RED, PL BLUE).
- **axis_of_advance** – Route or corridor for friendly advance.
- **attack_position** – Position for final preparations before launching an attack.
- **assembly_area** – Area where units assemble before operations or after moves.
- **line_of_departure** – Line from which attacking troops start their attack.
- **limit_of_advance** – Farthest point to which troops advance.
- **checkpoint** – Point along a route used for control, navigation, and reporting.
- **release_point** – Point where subordinate units are released from a route or column.
- **battle_position** – Main defensive position.
- **engagement_area** – Area where commander intends to destroy the enemy using fires.

### Selection rules

- For `control_measures.objectives[]`, the type is implicitly “objective”.
- Use one of these types when a control measure is described in text but not clearly categorized.

---

## 9\. Support Roles

**Field:**

- `fires.*` or narrative fields describing support roles (not usually direct schema fields, but useful semantics).

**Allowed values** (conceptual labels we might use in code or annotations):

```text
fires
engineers
air_defense
logistics
medical
surveillance
anti_tank
```

### Meanings

- **fires** – Artillery / mortar / other indirect fire support.
- **engineers** – Mobility, countermobility, survivability tasks (bridges, mines, obstacles).
- **air_defense** – Air defense units.
- **logistics** – Supply and transport support.
- **medical** – Medical and casualty evacuation.
- **surveillance** – Surveillance / observation assets (e.g., BFSR).
- **anti_tank** – Dedicated anti-tank elements.

_(These are more for context and internal logic than strict fields, but they guide how we interpret units and tasks.)_

---

## 10\. Boolean Fields

**Field(s):**

- `tasks[].conditions.on_order`
- `tasks[].conditions.be_prepared`
- `tasks[].is_main_effort` (if used)

### Meanings

- **conditions.on_order**

  - `true` if the OPORD uses phrasing like “on order”, “on signal” (task is not executed immediately).

- **conditions.be_prepared**

  - `true` if the OPORD uses “be prepared to…” and the task is contingent on future conditions.

- **is_main_effort** (if present)

  - `true` if the unit is explicitly designated as **main effort** (often at company level in BN OPORDs).

---

## 11\. ID Prefix Hints

Not strictly enforced by schema, but recommended.

**Conventions (from lexicon):**

```text
battalion  → BN_
company    → COY_
platoon    → PL_
section    → SEC_
detachment → DET_
task       → T
location   → LOC_
objective  → OBJ_
relation   → REL_
phase      → P
```

Examples:

- `unit_id = "COY_A"` for A Company.
- `unit_id = "PL_ATGM"` for ATGM Platoon.
- `task_id = "T1"`, `"T2a"`.
- `loc_id = "LOC_KIGALI_N"`.
- `cm_id = "OBJ_ALPHA"`.
- `phase_id = "P1"`.

Using consistent prefixes makes validation and debugging easier and helps models recognize patterns.

---

## 12\. Handling unknown or new terms

Even with this lexicon, OPORDs can contain:

- New unit types,
- New tactical verbs,
- New kinds of control measures.

**Rules:**

1.  **Try to map** the new term to an existing lexicon value that is **closest in meaning**.
2.  If no good match exists:

    - Prefer **leaving the controlled field empty** rather than introducing a random new value, or
    - Treat the term as free-text in a **note field** (`notes`, `description`), while keeping the controlled field stable.

3.  If a term appears **often and clearly has stable meaning**, we may later extend the lexicon and allow that term as a new value.

---

This `lexicon_reference.md` defines the **meaning** and **intended usage** of all current controlled vocabulary entries used in the battalion OPORD JSON schema.

- The schema file (`schema_reference.md`) tells you **where** these values go.
- The conversion guide (`conversion_guide_battalion.md`) will tell you **how** to pick them from real OPORD text.
