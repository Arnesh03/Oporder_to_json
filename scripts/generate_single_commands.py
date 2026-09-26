#!/usr/bin/env python3
"""
Build a labelled single-command evaluation set.

    uv run python scripts/generate_single_commands.py                 # 500 rows -> assets/eval/single_command_eval.jsonl
    uv run python scripts/generate_single_commands.py --n 300 --seed 7

Rows (JSONL): {"id", "source", "command", "label", "gold"}
  source "dataset":   every unique command in legacy/data/single_command.csv (label only, gold = null)
  source "synthetic": template-built commands whose expected fields are known. In `gold`,
                      a string/list = expected value, null = must be empty, true = must be filled (free text).
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "legacy" / "data" / "single_command.csv"
OUT_PATH = ROOT / "assets" / "eval" / "single_command_eval.jsonl"

UNITS = [
    "Alpha Company", "Bravo Company", "Charlie Company", "Delta Company", "A Company", "B Company", "C Company",
    "D Company", "Alpha Squad", "Bravo Squad", "Echo Team", "Foxtrot Unit", "Ghatak Platoon", "Charlie Platoon",
    "12 Infantry Battalion", "15 Infantry Battalion", "21 Mechanized Infantry Battalion", "7 Armoured Squadron",
    "17 Kumaon", "3 Jat", "5 Maratha Light Infantry", "9 Para SF Ghost Team", "2 Rajputana Rifles",
    "Sikh Regiment Alpha Company", "Ladakh Scouts Bravo Unit", "Assam Rifles Charlie Platoon",
    "Madras Regiment Delta Company", "Gorkha Rifles Delta Platoon", "101 Engineer Regiment", "Recce Troop",
]
PLACES = [
    "Grid NE-45K", "Grid RJ-23B", "Grid 38SMB448821", "Checkpoint Delta-4", "Checkpoint Kaveri", "Hill 402",
    "Point 4590", "Rally Point R-3", "FOB Falcon", "FOB Tawang South", "Observation Point OP-Sierra",
    "Bridge Sector Gamma", "Waypoint W-19", "Extraction Zone EZ-3", "Camp Frost-3", "Sector 7", "Urban Grid K-22",
    "Ridge Point Sierra", "Railhead Bhuj", "Harbour Area Lotus",
]
ORIGINS = [
    "Base Camp Shanti", "Jodhpur Base", "FOB Imphal East", "Siliguri Base", "Kupwara Forward Camp",
    "Amritsar Base", "Dimapur Transit Camp", "Assembly Area Viking", "Forward Post Longewala", "Staging Area Echo",
]
ROUTES = ["Route Red", "Route Blue", "Route Green", "Route Bamboo", "Route Snowline", "MSR Desert Fox",
          "MSR Punjab Axis", "Route Viper", "Route Cobra", "ASR 2"]
START_TIMES = ["0430 hrs IST", "0600 hrs", "2200 hrs IST", "0515 hrs", "1930 hrs", "0300 hrs IST", "2359 hrs"]
NLT_TIMES = ["1800 hrs", "0630 hrs", "2100 hrs IST", "0900 hrs", "1545 hrs"]
ETAS = ["14:30 IST", "06:45 IST", "22:10 IST", "17:00 IST", "09:20 IST"]
PURPOSES = ["to reinforce Bravo Company", "to secure the eastern flank", "to relieve 12 Garhwal",
            "to establish a blocking position", "to support the engineer breach", "to evacuate injured personnel"]
MOVE_CONDITIONS = [
    ("the bridge at Nala Crossing is down", "reroute via Route Green"),
    ("contact is made", "halt and report"),
    ("the primary route is blocked", "divert via the southern dune corridor"),
    ("visibility drops below 200 meters", "hold at the nearest checkpoint"),
    ("communication is lost", "continue to the objective independently"),
]
OBJECTIVES = {
    "Kigali": ["Kigali North", "Kigali East", "Kigali West"],
    "Objective Phoenix": ["Phoenix North", "Phoenix Central", "Phoenix South"],
    "Ridge Bravo": ["North Spur", "South Spur"],
    "Objective Iron": ["Iron East", "Iron West"],
    "Hill 5140": ["Knoll 5140A", "Knoll 5140B"],
    "Industrial Complex Red": ["Red Warehouse", "Red Power Plant"],
    "Objective Granite": ["Granite North", "Granite South"],
    "Bridge Alpha": ["Alpha Near Bank", "Alpha Far Bank"],
    "Pass Charlie": ["Charlie Heights", "Charlie Saddle"],
}
ATTACHED = ["attached troops", "attached engineer platoon", "attached reconnaissance troop",
            "attached mortar battery", "attached anti-tank platoon", "attached combat engineers"]
CAPTURE_TIMES = [("BY", "0300 hrs 11 Feb 25"), ("EBNLT", "0430 hrs 14 Mar 25"), ("BY", "2215 hrs 18 Apr 25"),
                 ("EBNLT", "0315 hrs 22 Jun 25"), ("BY", "0500 hrs 16 Jul 25"), ("BY", "1945 hrs 27 Sep 25")]
FUPS = ["Grid 34.0522 N, 76.2437 E", "Grid 26.9124 N, 75.7873 E", "Grid 38SMB448821", "Grid NE-88Z"]
PHASES = ["Phase 1", "Phase 2", "Phase 3"]
INSTRUCTIONS = ["maintain radio silence", "observe and report enemy movement", "maintain a defensive perimeter",
                "report status every 15 minutes", "stay in a low-visibility posture", "monitor radio channel 3"]
TIME_WINDOWS = ["until 1800 hrs", "till 2100 hrs IST", "for the next 48 hours", "until relieved by Mechanized Unit Alpha",
                "until 0600 hrs"]
SIGNALS = ["the 'Green Light' signal is received", "HQ issues Code Advance", "the Sunray signal is received"]


def _normalize_label(label: str) -> str:
    return re.sub(r"[\s_]+", "-", label.strip().upper())


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + (" and " if len(items) == 2 else ", and ") + items[-1]


def move_command(r: random.Random) -> tuple[str, dict]:
    u, frm, to, route = r.choice(UNITS), r.choice(ORIGINS), r.choice(PLACES), r.choice(ROUTES)
    st, eta, nlt, purpose = r.choice(START_TIMES), r.choice(ETAS), r.choice(NLT_TIMES), r.choice(PURPOSES)
    trigger, action = r.choice(MOVE_CONDITIONS)
    verb = r.choice(["move", "advance", "proceed", "relocate", "redeploy"])
    return r.choice([
        (f"{u} will {verb} from {frm} to {to} via {route}, starting at {st}.",
         {"unit": u, "from": frm, "to": to, "route": route, "start_time": st}),
        (f"{u} {verb} to {to}. ETA: {eta}.",
         {"unit": u, "from": None, "to": to, "route": None, "eta": eta}),
        (f"{u} to {verb} from {frm} to {to} along {route}. If {trigger}, {action}.",
         {"unit": u, "from": frm, "to": to, "route": route, "conditions": True}),
        (f"{u} will {verb} to {to} NLT {nlt} {purpose}.",
         {"unit": u, "from": None, "to": to, "end_time": nlt, "purpose": True}),
        (f"{u}, depart {frm} at {st} and {verb} to {to} {purpose}.",
         {"unit": u, "from": frm, "to": to, "start_time": st, "purpose": True}),
        (f"Move {u} from {frm} to {to} via {route}.",
         {"unit": u, "from": frm, "to": to, "route": route}),
        (f"{u} will {verb} toward {to} via {route}; expected arrival {eta}. If {trigger}, {action}.",
         {"unit": u, "from": None, "to": to, "route": route, "eta": eta, "conditions": True}),
    ])


def capture_command(r: random.Random) -> tuple[str, dict]:
    u, obj = r.choice(UNITS), r.choice(list(OBJECTIVES))
    subs, (tt, t) = OBJECTIVES[obj], r.choice(CAPTURE_TIMES)
    att, fup, phase, purpose = r.choice(ATTACHED), r.choice(FUPS), r.choice(PHASES), r.choice(PURPOSES)
    return r.choice([
        (f"{u} will capture {obj} {tt} {t}.",
         {"unit": u, "objective": obj, "attached_troops": None, "time_type": tt, "time": t}),
        (f"{u} and {att} will capture {obj}, to include {_join(subs)}, {tt} {t}.",
         {"unit": u, "attached_troops": att, "objective": obj, "sub_objectives": subs, "time_type": tt, "time": t}),
        (f"{u} will move from the Forming Up Point (FUP) at {fup} and capture {obj}, {tt} {t}.",
         {"unit": u, "objective": obj, "forming_up_point": fup, "time_type": tt, "time": t}),
        (f"{u} with {att} will seize {obj} in {phase} {purpose}.",
         {"unit": u, "attached_troops": att, "objective": obj, "phase": phase, "purpose": True}),
        (f"{u} will capture {obj} {purpose}, {tt} {t}.",
         {"unit": u, "objective": obj, "forming_up_point": None, "time_type": tt, "time": t, "purpose": True}),
    ])


def additional_set_command(r: random.Random) -> tuple[str, dict]:
    u, loc, ins, tw, sig = r.choice(UNITS), r.choice(PLACES), r.choice(INSTRUCTIONS), r.choice(TIME_WINDOWS), r.choice(SIGNALS)
    verb = r.choice(["hold position", "remain stationed", "maintain a defensive posture", "stay concealed", "hold ground"])
    fixed = {"unit": u, "from": None, "to": None, "location": loc}
    return r.choice([
        (f"{u} will {verb} at {loc} {tw}. {ins[0].upper() + ins[1:]}.",
         {**fixed, "time_window": tw, "instructions": True}),
        (f"{u} {verb} at {loc}. No movement authorized until {sig}.", fixed),
        (f"{u} to {verb} at {loc} and {ins}.",
         {**fixed, "time_window": None, "instructions": True}),
        (f"{u} will {verb} at {loc} {tw}; {ins}. Fall back only if directly engaged.",
         {**fixed, "time_window": tw, "instructions": True}),
    ])


GENERATORS = {"MOVE": move_command, "CAPTURE": capture_command, "ADDITIONAL-SET": additional_set_command}


def dataset_rows() -> list[dict]:
    rows, seen = [], set()
    with open(CSV_PATH, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            cmd = (r.get("Command") or "").strip()
            if cmd and cmd not in seen:  # the CSV has a few verbatim duplicates
                seen.add(cmd)
                rows.append({"source": "dataset", "command": cmd, "label": _normalize_label(r.get("Type") or ""), "gold": None})
    return rows


def build(n: int, seed: int) -> list[dict]:
    r = random.Random(seed)
    rows = dataset_rows()[:n]
    seen = {row["command"] for row in rows}
    labels = list(GENERATORS)
    i = 0
    while len(rows) < n:
        label = labels[i % len(labels)]  # round-robin keeps the synthetic part balanced
        command, gold = GENERATORS[label](r)
        if command not in seen:
            seen.add(command)
            rows.append({"source": "synthetic", "command": command, "label": label, "gold": gold})
            i += 1
    r.shuffle(rows)  # a partial run (e.g. stopped by a rate limit) is still a representative mix
    for k, row in enumerate(rows, 1):
        row["id"] = f"c{k:04d}"
    return [{"id": row["id"], **{k: v for k, v in row.items() if k != "id"}} for row in rows]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--n", type=int, default=500, help="total rows (dataset commands first, then synthetic)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    args = ap.parse_args()

    rows = build(args.n, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    counts: dict[str, int] = {}
    for row in rows:
        key = f"{row['source']}/{row['label']}"
        counts[key] = counts.get(key, 0) + 1
    print(f"Wrote {len(rows)} commands to {args.out}")
    for key in sorted(counts):
        print(f"  {key:26s} {counts[key]}")


if __name__ == "__main__":
    main()
