Example 2 – Multiple companies with different objectives

Text:

B Company will capture KIGALI SOUTH by 0200 hrs 11 Feb 25.
C Company will capture KIGALI EAST by 0300 hrs 11 Feb 25.

JSON:

[
{
"unit": "B_Coy",
"action": "capture",
"objective": "KIGALI SOUTH",
"location": "KIGALI SOUTH",
"time": {
"by": "0200 hrs 11 Feb 25",
"phase": "phase_1"
},
"purpose": null,
"contingency_type": null
},
{
"unit": "C_Coy",
"action": "capture",
"objective": "KIGALI EAST",
"location": "KIGALI EAST",
"time": {
"by": "0300 hrs 11 Feb 25",
"phase": "phase_1"
},
"purpose": null,
"contingency_type": null
}
]

Notes:

One sentence per task.

Each company gets its own JSON object.

Time and objectives differ per unit.

Example 3 – Reserve task

Text:

D Company will act as reserve for the battalion and will be prepared to move to reinforce any company as ordered.

JSON:

{
"unit": "D_Coy",
"action": "act_as_reserve",
"objective": "reinforce_any_company_as_ordered",
"location": null,
"time": null,
"purpose": "to reinforce companies in contact",
"contingency_type": "reserve"
}

Notes:

act_as_reserve is a doctrinal action.

contingency_type explicitly marks this as a reserve task.

No explicit time → time is null.

objective is a short textual description of what the reserve is for.

Example 4 – “Be prepared to capture” (contingency task)

Text:

C Company will be prepared to capture OBJECTIVE ALPHA if enemy counter-attacks from the east.

JSON:

{
"unit": "C_Coy",
"action": "be_prepared_to_capture",
"objective": "OBJECTIVE ALPHA",
"location": "OBJECTIVE ALPHA",
"time": null,
"purpose": "to counter enemy attack from the east",
"contingency_type": "be_prepared"
}

Notes:

Natural language “be prepared to capture” → action: "be_prepared_to_capture".

contingency_type: "be_prepared" indicates it is not a guaranteed task but a contingency.

Condition (“if enemy counter-attacks from the east”) is reflected in purpose.

Example 5 – Commando platoon in preliminary phase

Text:

Commando Platoon will demolish the bridge at POINT BRAVO and establish a roadblock on ROUTE RED before H-hour to prevent enemy reinforcement.

JSON:

[
{
"unit": "Commando_Platoon",
"action": "demolish_bridge",
"objective": "Bridge at POINT BRAVO",
"location": "POINT BRAVO",
"time": {
"by": "H-hour",
"phase": "preliminary"
},
"purpose": "to prevent enemy reinforcement over the bridge",
"contingency_type": null
},
{
"unit": "Commando_Platoon",
"action": "establish_roadblock",
"objective": "ROUTE RED",
"location": "ROUTE RED",
"time": {
"by": "H-hour",
"phase": "preliminary"
},
"purpose": "to prevent enemy reinforcement along ROUTE RED",
"contingency_type": null
}
]

Notes:

One sentence describes two doctrinally separate actions:

Demolish bridge.

Establish roadblock.

We create two JSON task frames.

Phase is preliminary because it happens before H-hour.

Example 6 – Defensive task with time window

Text:

A Company will occupy defensive positions on RIDGE X from H+1 hours to H+3 hours to block enemy advance along AXIS BLUE.

JSON:

{
"unit": "A_Coy",
"action": "occupy_defensive_position",
"objective": "defensive positions on RIDGE X",
"location": "RIDGE X",
"time": {
"window": {
"start": "H+1",
"end": "H+3"
},
"phase": "phase_2"
},
"purpose": "to block enemy advance along AXIS BLUE",
"contingency_type": null
}

Notes:

Time is a window (start, end).

purpose explains why the defense is established.

Example 7 – Battalion-level mission statement

Text:

12 Infantry Battalion will capture KIGALI and secure all approaches by 0600 hrs 11 Feb 25.

JSON (mission-level task):

{
"unit": "12_Inf_Bn",
"action": "capture",
"objective": "KIGALI",
"location": "KIGALI",
"time": {
"by": "0600 hrs 11 Feb 25",
"phase": "phase_1"
},
"purpose": "to secure all approaches to KIGALI",
"contingency_type": null
}

Notes:

This can be treated as the battalion mission task.

Subordinate company tasks (A/B/C Coy) typically support this mission with more specific objectives.

Usage Notes

These examples are patterns, not an exhaustive list.

When converting real OPORD text:

Follow the doctrinal constraints in doctrinal_constraints_battalion.md.

Use these examples to understand how to:

Map verbs to doctrinal actions.

Break down multi-action sentences into multiple tasks.

Represent time and phases.

Handle reserve and be-prepared tasks.

The JSON structure here is compatible with a schema that requires at least:

unit (string),

action (string),

objective (string),
with optional location, time, purpose, and contingency_type.
