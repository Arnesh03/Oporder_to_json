#!/usr/bin/env python3
"""Check the date-time-group grammar against every form the corpus writes, and a few it does not.

    uv run python scripts/test_dtg.py

Each case is (line, expected group, expected TimingType). The expected group is what should end
up in a DTG attribute: the order's own words with the introducer removed. Cases expecting None
are lines that contain digits but state no time, and are here because an over-eager pattern
turning "60-80 personnel" or "24 hours of operations" into a DTG is the failure that matters
most — it puts a value into the record that the order never gave.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.dtg import first, span  # noqa: E402

# (line, expected DTG text or None, expected TimingType or None)
CASES: list[tuple[str, str | None, int | None]] = [
    # ── clock + hrs + date, as OO33 writes it ──
    ("Capture Kigali North by 0100 hrs 11 Feb 2025.", "0100 hrs 11 Feb 2025", 1),
    ("Capture Kigali East by 0130 hrs on 11 Feb 2025.", "0130 hrs on 11 Feb 2025", 1),
    ("Capture Kigali West by 0245 hrs on 11 Feb 25.", "0245 hrs on 11 Feb 25", 1),
    ("Establish roadblock at Flats by 2330 hrs on 10 Feb 25.", "2330 hrs on 10 Feb 25", 1),
    ("Prepare and demolish bridge at Berm by 0030 hrs 11 Feb 25.", "0030 hrs 11 Feb 25", 1),
    ("D Company will capture Kigali West by 0245 hrs 11 Feb 25.", "0245 hrs 11 Feb 25", 1),

    # ── clock + time-zone letter + date, as the five-paragraph orders write it ──
    ("12 Infantry Battalion attacks to capture the village of RIVERFORD (OBJ RIVERFORD) "
     "not later than 0600Z 12 Apr 25 in order to secure the crossing.", "0600Z 12 Apr 25", 1),
    ("PHASE 1 begins at 0500Z 24 May 25.", "0500Z 24 May 25", 1),
    ("Planned H-hour for PHASE 2 assaults is 0730Z 26 May 25.", "0730Z 26 May 25", 1),
    ("H-hour for A Company's assault is 0530Z 12 Apr 25.", "0530Z 12 Apr 25", 1),

    # ── a qualitative hour ──
    ("Infiltrate NOT BEFORE last light 10 Feb 2025 hrs to selected rendezvous (RV).",
     "last light 10 Feb 2025", 2),
    ("Be prepared to move NOT BEFORE first light 12 Apr 25.", "first light 12 Apr 25", 2),

    # ── introducers that change the meaning ──
    ("...establish foothold earliest by not later than (EBNLT) 1200 hrs 11 Feb 25, so as to...",
     "1200 hrs 11 Feb 25", 1),
    ("Attack NLT 0600Z 12 Apr 25.", "0600Z 12 Apr 25", 1),
    ("Move with effect from 0600Z 12 Apr 25.", "0600Z 12 Apr 25", 2),
    ("Do not cross the line of departure before 0600Z 12 Apr 25.", "0600Z 12 Apr 25", 2),

    # ── forms the corpus does not contain but the schema admits ──
    ("Assault at H-hour.", "H-hour", 1),
    ("Secure the objective by H+2.", "H+2", 1),
    ("Operations commence on D-Day.", "D-Day", 1),
    ("Resupply by 12/04/25.", "12/04/25", 1),
    ("Report by 0600 hrs.", "0600 hrs", 1),
    ("Occupy the firm base by 2359Z.", "2359Z", 1),

    # ── digits that are not times ──
    ("Ammunition and rations carried for 24 hours of operations.", None, None),
    ("Enemy strength is estimated at 60-80 personnel with light machine guns.", None, None),
    ("Detach two x ATGM detachments to Commando Platoon for entire duration of operations.",
     None, None),
    ("A Company is the main effort and attacks along AXIS RED.", None, None),
    ("99 Infantry Brigade attacks to secure the RIVER LION valley.", None, None),
    ("Grouping. Orders later.", None, None),
]

# (line, expected FromDTG, expected ToDTG)
RANGES: list[tuple[str, str | None, str | None]] = [
    ("Attached from 0600Z to 1200Z 12 Apr 25.", "0600Z", "1200Z 12 Apr 25"),
    ("Under command 0600Z until 1800Z 12 Apr 25.", "0600Z", "1800Z 12 Apr 25"),
    ("Capture Kigali North by 0100 hrs 11 Feb 2025.", None, None),
    ("Establish roadblock by 2330 hrs 10 Feb 25 and demolish bridge by 0030 hrs 11 Feb 25.",
     None, None),
]


def main() -> int:
    bad = 0
    for line, want, want_type in CASES:
        got = first(line)
        got_text = got.text if got else None
        got_type = got.timing_type if got else None
        ok = got_text == want and got_type == want_type
        if not ok:
            bad += 1
            print(f"  FAIL  {line[:66]}")
            print(f"        want {want!r} (TimingType {want_type})")
            print(f"        got  {got_text!r} (TimingType {got_type})")
    for line, want_from, want_to in RANGES:
        a, b = span(line)
        got = (a.text if a else None, b.text if b else None)
        if got != (want_from, want_to):
            bad += 1
            print(f"  FAIL  range in {line[:56]}")
            print(f"        want {(want_from, want_to)!r}")
            print(f"        got  {got!r}")

    total = len(CASES) + len(RANGES)
    print(f"\n{total - bad} of {total} date-time cases pass.")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
