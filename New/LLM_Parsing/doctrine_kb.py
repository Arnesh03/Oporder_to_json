"""
app/doctrine_kb.py
------------------
Doctrinal knowledge bank containing military domain entity banks and
10 parameterized sentence templates based on FM 6-0 / FM 5-0 / FM 3-90.
"""

# 1. Authentic Military Entity Dictionaries
DOMAIN_BANKS = {
    "units": [
        "A Company",
        "Bravo Company",
        "Charlie Company",
        "Delta Company",
        "11 Infantry Battalion",
        "12 Infantry Battalion",
        "13 Infantry Battalion",
        "Commando Platoon",
        "Sixty-Three Brigade",
        "41 Infantry Brigade",
        "223 Armoured Brigade",
        "Two-Four Mechanized",
        "2-17th Field Artillery Regiment",
        "1st Brigade Combat Team",
        "Battery B, 1-320th Field Artillery",
        "1-66 Armor Battalion"
    ],
    "parents": [
        "12 Infantry Battalion",
        "52 Infantry Brigade",
        "Eleven Division",
        "Fifty-Eight Division",
        "Twenty-Eighth Division",
        "28th DIVARTY",
        "1st Cavalry Division",
        "3rd Infantry Division",
        "101st Airborne Division",
        "X Corps"
    ],
    "tasks": [
        "Capture",
        "Attack",
        "Breach",
        "Destroy",
        "Occupy",
        "Firebase",
        "Suppress",
        "Secure",
        "Defend",
        "Block",
        "In Reserve",
        "Clear",
        "Isolate",
        "Screen",
        "Neutralize",
        "Reinforce",
        "Hold"
    ],
    "start_locs": [
        "FUP Alpha",
        "Assembly Area Lion",
        "FUP Delta",
        "ORP Falcon",
        "Staging Area Bravo",
        "FUP Charlie",
        "FUP Echo",
        "PAA Blue",
        "TAA Cold",
        "Kigali North",
        "Line of Departure Red",
        "Assembly Area Green"
    ],
    "formations": [
        "two-front formation",
        "single file",
        "column formation",
        "line formation",
        "wedge formation",
        "box formation",
        "one-up formation",
        "two-up formation",
        "staggered column",
        "vee formation"
    ],
    "objectives": [
        "Kigali North",
        "Kigali East",
        "Kigali West",
        "obstacle belt at Paris",
        "bridge at Berm",
        "Mahe Plains",
        "breakout routes at Ulm",
        "perimeter around London",
        "grid 43R_UM1289",
        "bridgehead between Point APEX and Point NADIR",
        "Delhi-York canal sector",
        "Hill 402",
        "Objective Iron"
    ],
    "timing_types": [
        "DTG",
        "NLT",
        "NET",
        "on-order time",
        "by",
        "NB"
    ],
    "dtgs": [
        "110100Z FEB 25",
        "110130Z FEB 25",
        "110300Z FEB 25",
        "121200Z FEB 25",
        "110030Z FEB 25",
        "110530Z FEB 25",
        "110245Z FEB 25",
        "150215Z MAR 25",
        "150600Z MAR 25",
        "160400Z MAR 25",
        "201800Z APR 25"
    ],
    "purposes": [
        ("provide a firebase for {rel_unit}'s attack", "Provide Firebase"),
        ("assist {rel_unit} in deployment", "Assist in deployment"),
        ("protect {rel_unit} from armor counterattack", "Protect from counterattack"),
        ("enable {rel_unit}'s assault breach", "Enable assault breach"),
        ("induct {rel_unit} for the west attack", "Induct for attack"),
        ("supporting {rel_unit}'s attack", "Support attack"),
        ("so {rel_unit} can complete their investment and capture", "Enable investment and capture"),
        ("enable follow-on {rel_unit} breakout", "Enable breakout"),
        ("reinforce {rel_unit}'s forward positions", "Reinforce positions"),
        ("screen the flank of {rel_unit}", "Screen flank")
    ],
    "signals": [
        "green star flare",
        "red flare",
        "codeword VICTOR upon breach",
        "amber flare on lock-in",
        "two green smoke",
        "yellow over red pyro on success",
        "codeword EAGLE once in place",
        "white star cluster",
        "red smoke on mission complete",
        "codeword TITAN on secure voice",
        "white smoke on the objective",
        "red over green pyrotechnic"
    ],
    "remarks": [
        "maintain radio silence",
        "primary counterattack element",
        "secure dry canal bed",
        "screen western avenues",
        "emplace ATGM teams on the high ground",
        "avoid southern minefields",
        "prepare for armor passage of lines",
        "provide maximum cyclic suppression",
        "high-explosive priority",
        "keep bridging units protected",
        "keep eyes open for enemy patrols",
        "bypass non-critical obstacles"
    ]
}

# 2. 10 Doctrinal Sentence Templates
TEMPLATES = [
    # Template 1: Standard Complete Offensive Assault
    {
        "id": "T01",
        "pattern": "In {phase}, {unit} from {parent} will move from {start_loc} in {formation} to {task} {objective} by {timing_type} {dtg} to {purpose_phrase}, signaling success with {signal}; remarks, {remarks}.",
        "description": "Standard complete offensive/capture command with formation, purpose, signal and remarks."
    },
    # Template 2: Tactical Reserve & Counterattack Order
    {
        "id": "T02",
        "pattern": "{phase}, let's see, {unit} out of {parent}, have them deploy from {start_loc}, {formation}... well, they aren't attacking, their job is to remain {task} behind {related_to}'s push onto {objective} until {timing_type} {dtg}, pop a {signal} when established, purpose is {purpose_phrase}; remarks, {remarks}.",
        "description": "Conversational reserve deployment order with informal verbal phrasing."
    },
    # Template 3: Obstacle Reduction / Breach Tasking
    {
        "id": "T03",
        "pattern": "In {phase}, {unit} ex {parent} will step off from {start_loc} in {formation} to {task} the {objective} by {timing_type} {dtg} to {purpose_phrase}, sending {signal}; remarks, {remarks}.",
        "description": "Combat engineer/maneuver breach order with obstacle target and codeword confirmation."
    },
    # Template 4: Area Containment & Blocking Mission
    {
        "id": "T04",
        "pattern": "Okay, look at the {objective} situation... {unit} under {parent}, moving from {start_loc}, {formation}... wait, don't clear the city, the real intent is simply to {task} the {objective} by {timing_type} {dtg} so {related_to} can {purpose_phrase}, shoot {signal}; remarks, {remarks}.",
        "description": "Blocking/containment mission with colloquial disfluencies and negative clarification."
    },
    # Template 5: Deep Reconnaissance / Bridge Demolition Tasking
    {
        "id": "T05",
        "pattern": "In {phase}, {unit} from {parent} will advance from {start_loc} in {formation} to {task} the {objective} by {timing_type} {dtg} to {purpose_phrase}, signaling completion with {signal}; remarks, {remarks}.",
        "description": "Pre-phase destruction/interdiction task with security and ATGM constraints."
    },
    # Template 6: Fortified Objective Assault & Unit Induction
    {
        "id": "T06",
        "pattern": "{phase} on the map: {unit}, {parent}, launching out of {start_loc} arrayed {formation}... scratch their holding task, their clear mandate is to {task} the fortified positions at {objective} by {timing_type} {dtg}, shoot {signal}, so they can {purpose_phrase}; remarks, {remarks}.",
        "description": "Attack order with verbal correction ('scratch their holding task') and pyrotechnic signal."
    },
    # Template 7: Pivot Occupation & Passage of Lines
    {
        "id": "T07",
        "pattern": "In {phase}, {unit} ex {parent} will advance from {start_loc} in {formation} to {task} the pivot at {objective} by {timing_type} {dtg} to {purpose_phrase}, reporting {signal}; remarks, {remarks}.",
        "description": "Pivot occupation order preparing for follow-on armor passage of lines."
    },
    # Template 8: Support by Fire / Firebase Tasking
    {
        "id": "T08",
        "pattern": "For {phase} planning, {unit} ex {parent}, stepping off from {start_loc} in {formation}... don't send them assaulting into the teeth of the bunker, their distinct role is to {task} against enemy positions on {objective} by {timing_type} {dtg} to {purpose_phrase}, popping {signal}; remarks, {remarks}.",
        "description": "Fire support/firebase order with cyclic suppression instructions."
    },
    # Template 9: Division Artillery Counterfire / Suppression Tasking
    {
        "id": "T09",
        "pattern": "In {phase}, {unit} under {parent} will employ from {start_loc} in {formation} to {task} enemy artillery at {objective} by {timing_type} {dtg} to {purpose_phrase}, firing {signal}; remarks, {remarks}.",
        "description": "Artillery suppression tasking from PAA with high-explosive priority."
    },
    # Template 10: Wet Gap / Bridgehead Security Tasking
    {
        "id": "T10",
        "pattern": "Alright, {phase} wet gap: {unit} under {parent}, deploying from {start_loc}, {formation}... regardless of the enemy delaying screen, the priority mission is to {task} the {objective} {timing_type} {dtg} to {purpose_phrase}, sending {signal}; remarks, {remarks}.",
        "description": "Bridgehead security order to enable follow-on division breakout."
    }
]
