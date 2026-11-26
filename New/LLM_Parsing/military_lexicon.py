"""
military_lexicon.py
-------------------
Master Military Lexicon, Acronyms, Control Measures, and Synonyms Dictionary.
Designed for LLM context injection, rule-based extraction, and entity normalization.
Based on FM 6-0, FM 5-0, FM 3-90, and FM 1-02.1.
"""

MILITARY_LEXICON = {
    # 1. Control Measures & Tactical Locations (Where / From Where)
    "control_measures": {
        "FUP": {
            "full_name": "Forming Up Point",
            "synonyms": ["Forming Up Point", "FUP", "forming-up point", "FUP point"],
            "description": "The final position occupied by an assault force prior to crossing the line of departure."
        },
        "AA": {
            "full_name": "Assembly Area",
            "synonyms": ["Assembly Area", "AA", "staging area", "holding area"],
            "description": "An area a unit occupies to prepare for future operations."
        },
        "ORP": {
            "full_name": "Objective Rally Point",
            "synonyms": ["Objective Rally Point", "ORP", "rally point", "patrol base"],
            "description": "A point out of sight, sound, and small-arms fire from the objective."
        },
        "PAA": {
            "full_name": "Position Area for Artillery",
            "synonyms": ["Position Area for Artillery", "PAA", "gun line", "firing position", "artillery position"],
            "description": "An area assigned to an artillery unit for deployment and firing."
        },
        "TAA": {
            "full_name": "Tactical Assembly Area",
            "synonyms": ["Tactical Assembly Area", "TAA", "forward staging area"],
            "description": "An area that provides concealment, security, and space for final coordination."
        },
        "LD": {
            "full_name": "Line of Departure",
            "synonyms": ["Line of Departure", "LD", "line of contact", "step-off line"],
            "description": "A line designated to coordinate the departure of attack elements."
        },
        "PL": {
            "full_name": "Phase Line",
            "synonyms": ["Phase Line", "PL", "control line"],
            "description": "A line utilized to control forward movement and coordinate timing across units."
        },
        "MSR": {
            "full_name": "Main Supply Route",
            "synonyms": ["Main Supply Route", "MSR", "axis of supply", "resupply corridor"],
            "description": "The primary route designated for logistics and sustainment traffic."
        },
        "OBJ": {
            "full_name": "Objective",
            "synonyms": ["Objective", "OBJ", "target area", "target grid"],
            "description": "The physical location, terrain feature, or force to be captured, seized, or destroyed."
        }
    },

    # 2. Timing Qualifiers (When)
    "timing_qualifiers": {
        "DTG": {
            "full_name": "Date-Time Group",
            "synonyms": ["DTG", "by DTG", "at DTG", "effective DTG", "DateTime Group"],
            "description": "Exact standard military timestamp (DDHHMMZ MON YY)."
        },
        "NLT": {
            "full_name": "No Later Than",
            "synonyms": ["No Later Than", "NLT", "by NLT", "before", "deadline"],
            "description": "The latest possible time a unit must complete or initiate a task."
        },
        "NET": {
            "full_name": "Not Earlier Than",
            "synonyms": ["Not Earlier Than", "NET", "not before", "NB", "earliest start"],
            "description": "The earliest time a unit is authorized to commence an action."
        },
        "O/O": {
            "full_name": "On-Order",
            "synonyms": ["On-Order", "O/O", "on order", "on-order time", "upon order"],
            "description": "A mission to be executed at an unannounced time upon receiving the command."
        },
        "B/P": {
            "full_name": "Be-Prepared",
            "synonyms": ["Be-Prepared", "B/P", "be prepared to", "contingency order"],
            "description": "A secondary contingency task to be executed if conditions permit."
        },
        "H-Hour": {
            "full_name": "H-Hour",
            "synonyms": ["H-Hour", "H hour", "H-hr", "start time"],
            "description": "The specific hour on D-Day on which operations commence."
        }
    },

    # 3. Tactical Mission Tasks & Synonyms (What)
    "tactical_tasks": {
        "Capture": {
            "canonical": "Capture",
            "synonyms": ["Capture", "Seize", "Take", "Assault and Seize", "Secure control of"],
            "category": "Offensive",
            "compatible_purposes": ["Provide Firebase", "Enable breakout", "Induct follow-on attack", "Isolate enemy force"]
        },
        "Attack": {
            "canonical": "Attack",
            "synonyms": ["Attack", "Assault", "Engage", "Conduct offensive against", "Strike"],
            "category": "Offensive",
            "compatible_purposes": ["Induct for attack", "Disrupt enemy counterattack", "Seize terrain foothold"]
        },
        "Breach": {
            "canonical": "Breach",
            "synonyms": ["Breach", "Clear lane", "Reduce obstacle", "Penetrate obstacle belt", "Create passage"],
            "category": "Mobility / Counter-Mobility",
            "compatible_purposes": ["Assist deployment", "Open assault lanes", "Enable armor passage of lines"]
        },
        "Destroy": {
            "canonical": "Destroy",
            "synonyms": ["Destroy", "Demolish", "Neutralize completely", "Eliminate", "Blow bridge"],
            "category": "Interdiction / Fires",
            "compatible_purposes": ["Protect from counterattack", "Deny enemy mobility", "Sever enemy supply lines"]
        },
        "Occupy": {
            "canonical": "Occupy",
            "synonyms": ["Occupy", "Establish position on", "Take up position at", "Secure pivot at"],
            "category": "Maneuver / Staging",
            "compatible_purposes": ["Prepare for armor passage of lines", "Secure staging area", "Facilitate forward movement"]
        },
        "Firebase": {
            "canonical": "Firebase",
            "synonyms": ["Firebase", "Provide firebase", "Support by Fire", "Establish fire support base", "Deliver cyclic fire"],
            "category": "Fire Support",
            "compatible_purposes": ["Support assault", "Suppress enemy strongpoint", "Cover advancing company"]
        },
        "Suppress": {
            "canonical": "Suppress",
            "synonyms": ["Suppress", "Neutralize", "Silence battery", "Deliver counterfire on"],
            "category": "Fires",
            "compatible_purposes": ["Enable assault breach", "Protect air corridor", "Silence enemy artillery"]
        },
        "Block": {
            "canonical": "Block",
            "synonyms": ["Block", "Contain", "Isolate", "Deny breakout routes at", "Establish blocking position"],
            "category": "Defensive / Containment",
            "compatible_purposes": ["Enable investment and capture", "Prevent enemy reinforcement", "Contain hostile breakout"]
        },
        "In Reserve": {
            "canonical": "In Reserve",
            "synonyms": ["In Reserve", "Hold in reserve", "Remain in reserve", "Follow and assume", "Reserve force"],
            "category": "Reserve / Support",
            "compatible_purposes": ["Primary counterattack element", "Reinforce forward positions", "Support main effort"]
        },
        "Defend": {
            "canonical": "Defend",
            "synonyms": ["Defend", "Hold perimeter around", "Establish defensive sector at", "Fortify and hold"],
            "category": "Defensive",
            "compatible_purposes": ["Protect key terrain", "Screen flank", "Prevent enemy penetration"]
        },
        "Secure": {
            "canonical": "Secure",
            "synonyms": ["Secure", "Hold bridgehead", "Establish security at", "Safeguard crossing"],
            "category": "Security",
            "compatible_purposes": ["Enable follow-on division breakout", "Protect bridging units", "Deny enemy access"]
        },
        "Move": {
            "canonical": "Move",
            "synonyms": ["Move", "Advance", "Relocate", "Displace to", "March"],
            "category": "Movement",
            "compatible_purposes": ["Reposition for phase execution", "Link up with friendly force"]
        }
    },

    # 4. Unit Echelons & Abbreviations (Who & Parent)
    "echelons": {
        "Platoon": ["Platoon", "Plt", "1st Plt", "2nd Plt", "Commando Platoon"],
        "Company": ["Company", "Coy", "Co", "A Company", "Bravo Coy", "Charlie Company", "Delta Co"],
        "Battalion": ["Battalion", "Bn", "BN", "11 Infantry Battalion", "12 Infantry Battalion", "13 Infantry Battalion", "1-66 Armor Battalion"],
        "Brigade": ["Brigade", "Bde", "BDE", "Brigade Combat Team", "BCT", "52 Infantry Brigade", "Sixty-Three Brigade", "41 Infantry Brigade", "223 Armoured Brigade"],
        "Division": ["Division", "Div", "DIV", "Eleven Division", "Fifty-Eight Division", "Twenty-Eighth Division", "1st Cavalry Division"],
        "DIVARTY": ["Division Artillery", "DIVARTY", "28th DIVARTY"]
    },

    # 5. Formations (Array)
    "formations": {
        "two_front": ["two-front formation", "two-front", "2 front", "two up", "two-up formation"],
        "one_up": ["one-up formation", "one up", "1 front", "one-front"],
        "single_file": ["single file", "file formation", "column file"],
        "column": ["column formation", "column", "column box"],
        "line": ["line formation", "line", "extended line"],
        "wedge": ["wedge formation", "wedge", "tactical wedge"],
        "box": ["box formation", "box", "diamond formation"]
    },

    # 6. Visual & Pyrotechnic Signals (Success Signal)
    "signals": {
        "green_star_flare": ["green star flare", "green flare", "pop green star"],
        "red_flare": ["red flare", "pop red flare", "red pyrotechnic"],
        "amber_flare": ["amber flare", "shoot amber flare on lock-in"],
        "white_star_cluster": ["white star cluster", "popping white star cluster", "white star"],
        "green_smoke": ["two green smoke", "green smoke", "pop green smoke"],
        "red_smoke": ["red smoke", "firing red smoke on mission complete"],
        "yellow_over_red": ["yellow over red pyro on success", "yellow over red"],
        "red_over_green": ["red over green pyrotechnic", "red over green"],
        "codeword_victor": ["codeword VICTOR upon breach", "codeword VICTOR"],
        "codeword_eagle": ["codeword EAGLE once in place", "codeword EAGLE"],
        "codeword_titan": ["codeword TITAN on secure voice", "codeword TITAN"]
    }
}

# Top-level exports for direct import
CONTROL_MEASURES = MILITARY_LEXICON["control_measures"]
TIMING_QUALIFIERS = MILITARY_LEXICON["timing_qualifiers"]
TACTICAL_TASKS = MILITARY_LEXICON["tactical_tasks"]
ECHELONS = MILITARY_LEXICON["echelons"]
FORMATIONS = MILITARY_LEXICON["formations"]
SIGNALS = MILITARY_LEXICON["signals"]
