#!/usr/bin/env python3
"""Build the verified gold record for OO33, with the paragraph each row was read from.

Every row below cites the block id (from app.doc_blocks.segment) whose text it was read from,
and the script refuses to write the file unless each cited block really does exist and every
quoted string really does occur in it. The gold is therefore checkable rather than asserted:
run this script and it either reproduces the file or names the row that no longer holds.

Conventions, stated because the specification does not state them and a reader will ask:

  * Grouping holds only attachments the order states. A battalion order does not say that its
    own companies are grouped to it, so those rows are not invented.
  * AreaDefining holds areas THIS order defines for its own operation. Paris, Ulm, London and
    the Projection Area belong to the formations above and are recorded in OwnSitInfo instead.
  * OwnSitInfo takes UnitName = the issuing unit throughout, SubUnit = the friendly formation
    named in SITUATION > Own, Task = that formation's task as the order words it. No parentage
    is inferred.
  * UnitData holds the battalion and the elements it is built from (the sub-unit headings and
    the platoons named inside them). Attached detachments are recorded in Grouping, which is
    where their attachment is the fact.
  * ComdElectr is empty: COMMAND AND ELECTRONICS says what the section will contain and names
    no headquarters, phase or location. An empty table is the correct answer.
  * UnitData.RelatedTask is the unit's principal task — the one that takes an objective, or
    the first the order gives it — worded as the order words it, without the phase label, the
    subject or the deadline; the deadline goes in the row's own DTG attribute. The first draft
    of this file picked an arbitrary task per unit and left DTG empty, which made two units'
    rows unreproducible from any stated rule; both were revised once, before any model was
    scored against them, and the revision is recorded here rather than left silent.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.doc_blocks import segment            # noqa: E402
from app.schema_v2 import template, tables, validate, row_template  # noqa: E402

DOC = ROOT / "assets/examples/OO33_unprotected/OO33_unprotected.docx"
OUT = ROOT / "assets/examples/OO33_unprotected/OO33_unprotected.json"
PROV = ROOT / "assets/examples/OO33_unprotected/OO33_unprotected.provenance.json"

# (row dict, [block ids it was read from])
GOLD: dict[str, list[tuple[dict, list[str]]]] = {}

META = ({
    "UnitName": "12 Infantry Battalion",
    "PlayerName": "",
    "OwnEn": 1,
    "OpOrdNumber": None,
    "OpOrdInfo": "12 Infantry Battalion Orders",
    "Mission": "12 Infantry Battalion and attached troops will capture Kigali, to include Kigal North, "
               "Kigali East, and Kigali West, by 0300 hrs on 11 Feb 25.",
    "NoOfPhases": 2,
    "PrelimOps": "Commando Platoon will establish roadblock at Area Flat by 2330 hrs 10 Feb 25 and "
                 "demolish bridge at Berm by 0030 hrs 11 Feb 25.",
}, ["p000", "p011", "p014", "p015"])

GOLD["PrelimOpsInfo"] = [
    ({"UnitName": "12 Infantry Battalion", "PrelimOps": "establish roadblock at Area Flat",
      "Task": "establish", "TaskedUnit": "Commando Platoon", "DTG": "2330 hrs 10 Feb 25",
      "Remarks": "Preliminary Operations. Commando Platoon will establish roadblock at Area Flat by "
                 "2330 hrs 10 Feb 25 and demolish bridge at Berm by 0030 hrs 11 Feb 25."}, ["p015"]),
    ({"UnitName": "12 Infantry Battalion", "PrelimOps": "demolish bridge at Berm",
      "Task": "demolish", "TaskedUnit": "Commando Platoon", "DTG": "0030 hrs 11 Feb 25",
      "Remarks": "Preliminary Operations. Commando Platoon will establish roadblock at Area Flat by "
                 "2330 hrs 10 Feb 25 and demolish bridge at Berm by 0030 hrs 11 Feb 25."}, ["p015"]),
]

GOLD["PhaseInfo"] = [
    ({"UnitName": "12 Infantry Battalion", "PhNumer": 1, "Task": 2}, ["p016"]),
    ({"UnitName": "12 Infantry Battalion", "PhNumer": 2, "Task": 2}, ["p017"]),
]


def T(**kw):
    row = row_template("Tasking")
    row.update(kw)
    return row


GOLD["Tasking"] = [
    (T(Phaseno=1, UnitName="A Company", Task=2, Objective="Kigali North", TimingType=1,
       DTG="0100 hrs 11 Feb 2025", Remarks="Phase 1. Capture Kigali North by 0100 hrs 11 Feb 2025."), ["p024"]),
    (T(Phaseno=2, UnitName="A Company", Task=3, RelatedTo="D Company", RelatedToPuropse="1",
       Objective="Kigali West",
       Remarks="Phase 2. Provide firebase to D Company attack on Kigali West."), ["p025"]),

    (T(Phaseno=1, UnitName="B Company", Task=2, Objective="Kigali East", TimingType=1,
       DTG="0130 hrs on 11 Feb 2025",
       Remarks="Capture Kigali East by 0130 hrs on 11 Feb 2025."), ["p031", "p032"]),
    (T(Phaseno=1, UnitName="B Company", Task=2, Objective="Kigali West",
       Remarks="Be prepared to capture Kigali West if assessed to be not strongly held."), ["p031", "p033"]),
    (T(Phaseno=2, UnitName="B Company", Task="induct", RelatedTo="D Company", RelatedToPuropse="1",
       Objective="Kigali West",
       Remarks="Phase 2. Induct D Company for attack on Kigali West."), ["p034"]),

    (T(Phaseno=None, UnitName="C Company", Task=1,
       Remarks="C Company will act as reserve to all phases of operations."), ["p018"]),
    (T(Phaseno=1, UnitName="C Company", Task=1, RelatedTo="B Company", RelatedToPuropse="1",
       Objective="Kigali East",
       Remarks="Phase 1. Act as reserve to B Company attack on Kigali East."), ["p038"]),
    (T(Phaseno=2, UnitName="C Company", Task=1, RelatedTo="D Company", RelatedToPuropse="1",
       Objective="Kigali West",
       Remarks="Phase 2. Act as reserve to D Company for attack on Kigali West."), ["p039"]),

    (T(Phaseno=1, UnitName="D Company", Task=1, RelatedTo="A Company", RelatedToPuropse="1",
       Objective="Kigali North",
       Remarks="Phase 1. Act as reserve to A Company attack on Kigali North."), ["p045"]),
    (T(Phaseno=2, UnitName="D Company", Task=2, Objective="Kigali West", TimingType=1,
       DTG="0245 hrs on 11 Feb 25",
       Remarks="Phase 2. Capture Kigali West by 0245 hrs on 11 Feb 25."), ["p046"]),

    (T(Phaseno=None, UnitName="Commando Platoon", Task="infiltrate", Objective="selected rendezvous (RV)",
       TimingType=2, DTG="last light 10 Feb 2025",
       Remarks="Infiltrate NOT BEFORE last light 10 Feb 2025 hrs to selected rendezvous (RV)."), ["p053"]),
    (T(Phaseno=None, UnitName="Commando Platoon", Task="establish", Objective="roadblock at Flats",
       TimingType=1, DTG="2330 hrs on 10 Feb 25",
       Remarks="Establish roadblock at Flats by 2330 hrs on 10 Feb 25."), ["p054"]),
    (T(Phaseno=None, UnitName="Commando Platoon", Task="demolish", Objective="bridge at Berm",
       TimingType=1, DTG="0030 hrs 11 Feb 25",
       Remarks="Prepare and demolish bridge at Berm by 0030 hrs 11 Feb 25."), ["p055"]),
    (T(Phaseno=None, UnitName="Commando Platoon", Task="engage",
       Objective="oncoming enemy armour and any counterattack force",
       Remarks="Be prepared to engage oncoming enemy armour and any counterattack force."), ["p056"]),
]


def G(**kw):
    row = row_template("Grouping")
    row.update(kw)
    return row


GOLD["Grouping"] = [
    (G(UnitName="Artillery Forward Observation Officer (FOO)", GroupedTo="A Company", Phaseno=1,
       Duration=2, Remarks="Artillery Forward Observation Officer (FOO) for Phase 1 only."), ["p021"]),
    (G(UnitName="Battlefield Surveillance Radar (BFSR) detachment", GroupedTo="A Company",
       Remarks="Battlefield Surveillance Radar (BFSR) detachment."), ["p022"]),

    (G(UnitName="Artillery FOO", GroupedTo="B Company", Remarks="Artillery FOO."), ["p028"]),
    (G(UnitName="BFSR detachment", GroupedTo="B Company", Remarks="BFSR detachment."), ["p029"]),

    (G(UnitName="", GroupedTo="C Company", Remarks="Grouping. Orders later."), ["p036"]),

    (G(UnitName="BFSR Detachment", GroupedTo="D Company", Phaseno=1, Duration=2,
       Remarks="Phase 1. BFSR Detachment."), ["p042"]),
    (G(UnitName="Artillery FOO", GroupedTo="D Company", Phaseno=2, Duration=2,
       Remarks="Phase 2. Artillery FOO (from A Company in Phase 1)."), ["p043"]),

    (G(UnitName="Artillery FOO", GroupedTo="Commando Platoon",
       Remarks="Artillery FOO from medium regiment (to be discussed)"), ["p049"]),
    (G(UnitName="Demolition detachment", GroupedTo="Commando Platoon",
       Remarks="Demolition detachment from Divisional Engineer Regiment."), ["p050"]),
    (G(UnitName="ATGM detachments", Qty=2, GroupedTo="Commando Platoon",
       Remarks="Two x ATGM detachments."), ["p051"]),

    (G(UnitName="ATGM detachments", Qty=2, GroupedTo="Commando Platoon", Duration=1,
       Remarks="Antitank Platoon. Detach two x ATGM detachments to Commando Platoon for entire "
               "duration of operations."), ["p059"]),
    (G(UnitName="BFSR detachments", GroupedTo="",
       Remarks="Surveillance Platoon. Detach BFSR detachments to companies as ordered."), ["p060"]),
]


def A(**kw):
    row = row_template("AreaDefining")
    row.update(kw)
    return row


GOLD["AreaDefining"] = [
    (A(AreaType="Objective", RelatedTask="capture", DTG="0300 hrs on 11 Feb 25", Remarks="Kigali"), ["p011"]),
    (A(AreaType="Objective", Phaseno=1, RelatedTask="capture", DTG="0100 hrs 11 Feb 2025",
       Remarks="Kigali North"), ["p024"]),
    (A(AreaType="Objective", Phaseno=1, RelatedTask="capture", DTG="0130 hrs on 11 Feb 2025",
       Remarks="Kigali East"), ["p032"]),
    (A(AreaType="Objective", Phaseno=2, RelatedTask="capture", DTG="0245 hrs on 11 Feb 25",
       Remarks="Kigali West"), ["p046"]),
    (A(AreaType="Area", RelatedTask="establish roadblock", DTG="2330 hrs on 10 Feb 25",
       Remarks="Flats"), ["p054"]),
    (A(AreaType="Bridge", RelatedTask="demolish bridge", DTG="0030 hrs 11 Feb 25", Remarks="Berm"), ["p055"]),
    (A(AreaType="RV", RelatedTask="infiltrate", DTG="last light 10 Feb 2025",
       Remarks="selected rendezvous (RV)"), ["p053"]),
]


def U(**kw):
    row = row_template("UnitData")
    row.update(kw)
    return row


GOLD["UnitData"] = [
    (U(UnitName="12 Infantry Battalion", DTG="0300 hrs on 11 Feb 25",
       RelatedTask="capture Kigali, to include Kigal North, Kigali East, and Kigali West"), ["p011"]),
    (U(UnitName="A Company", Phaseno=1, RelatedTask="Capture Kigali North",
       DTG="0100 hrs 11 Feb 2025"), ["p019", "p024"]),
    (U(UnitName="B Company", Phaseno=1, RelatedTask="Capture Kigali East",
       DTG="0130 hrs on 11 Feb 2025"), ["p026", "p032"]),
    (U(UnitName="C Company", RelatedTask="act as reserve to all phases of operations"), ["p035", "p018"]),
    (U(UnitName="D Company", Phaseno=2, RelatedTask="Capture Kigali West",
       DTG="0245 hrs on 11 Feb 25"), ["p040", "p046"]),
    (U(UnitName="Commando Platoon", DTG="last light 10 Feb 2025",
       RelatedTask="Infiltrate NOT BEFORE last light 10 Feb 2025 hrs to selected rendezvous (RV)"),
     ["p047", "p053"]),
    (U(UnitName="Support Company"), ["p057"]),
    (U(UnitName="Antitank Platoon",
       RelatedTask="Detach two x ATGM detachments to Commando Platoon for entire duration of operations"),
     ["p059"]),
    (U(UnitName="Surveillance Platoon",
       RelatedTask="Detach BFSR detachments to companies as ordered"), ["p060"]),
    (U(UnitName="Artillery"), ["p061"]),
]

GOLD["SitInfo"] = [
    ({"UnitName": "12 Infantry Battalion",
      "Ensit": "An infantry brigade supported by a regiment of armour and other elements is deployed on "
               "canal and strong points, with a company FZDL at Kigali. Kigali is supported by minefields, "
               "and has known emplacement of antitank guided missiles. Enemy armour is deployed towards "
               "the South, with a combat team in the forward zone.",
      "OwnSit": "As part of 22 Corps operations, 11 Infantry Divisions (with mechanized battalion ex 223 "
                "Armoured Regiment under command) will establish foothold on enemy defenses earliest by "
                "not later than (EBNLT) 1200 hrs 11 Feb 25, so as to induct 223 Armoured Brigade to a "
                "Projection Area 20 km West of Ulm."}, ["p006", "p008"]),
]


def O(**kw):
    row = row_template("OwnSitInfo")
    row.update(kw)
    return row


GOLD["OwnSitInfo"] = [
    (O(UnitName="12 Infantry Battalion", SubUnit="11 Infantry Divisions",
       Task="establish foothold on enemy defenses earliest by not later than (EBNLT) 1200 hrs 11 Feb 25"), ["p008"]),
    (O(UnitName="12 Infantry Battalion", SubUnit="223 Armoured Brigade",
       Task="induct to a Projection Area 20 km West of Ulm"), ["p008"]),
    (O(UnitName="12 Infantry Battalion", SubUnit="52 Infantry Brigade",
       Task="establish passage south of canal, capturing Paris and Kigali, and Mahe Plains, in phases 1 "
            "and 2 of brigade operations respectively"), ["p009"]),
    (O(UnitName="12 Infantry Battalion", SubUnit="41 Infantry Brigade",
       Task="establish bridgehead on canal in the north"), ["p009"]),
    (O(UnitName="12 Infantry Battalion", SubUnit="63 Infantry Brigade",
       Task="isolate Ulm and London in Phase 2 of divisional operation"), ["p009"]),
    (O(UnitName="12 Infantry Battalion", SubUnit="58 Infantry Division",
       Task="invest and capture London and Ulm, and assist 223 Armoured Brigade operations towards the "
            "Projection Area"), ["p009"]),
]

GOLD["ComdElectr"] = []

# Paragraphs that carry no value for any of the ten tables, and why. Recorded so the mapping can
# say "not mapped, for this reason" instead of saying nothing.
UNMAPPED = {
    "p002": "Terrain is given by reference to a sketch; the ten tables have no terrain attribute.",
    "p003": "Deferred by the order itself.",
    "p014": "Counted into MetaData.NoOfPhases; carries nothing else.",
    "p062": "Artillery grouping and tasks are deferred by the order.",
    "p064": "Section preamble.",
    "p065": "Placeholder: names what the section will contain, states no value.",
    "p066": "Placeholder: names what the section will contain, states no value.",
    "p067": "Placeholder: names what the section will contain, states no value.",
    "p068": "Placeholder.",
    "p070": "Section preamble.",
    "p071": "Placeholder: no logistics attribute exists in the ten tables.",
    "p072": "Placeholder: no logistics attribute exists in the ten tables.",
    "p073": "Placeholder: no logistics attribute exists in the ten tables.",
    "p074": "Commentary on how orders are written, not an order.",
    "p075": "Stray heading.",
    "p077": "Placeholder: names what the section will contain; no HQ, phase or location is given.",
    "p078": "Placeholder: no frequency attribute exists in the ten tables.",
    "p079": "Placeholder: no HQ location is actually given, so ComdElectr stays empty.",
}


def _expand(blocks: dict, ids: list[str]) -> list[str]:
    """Add the headings that scope a body paragraph.

    A tasking row's UnitName is not in the paragraph that states the task — "Capture Kigali
    North by 0100 hrs" never says whose task it is. The unit comes from the heading above it,
    and the order's title names the issuing unit, so both are part of the row's provenance.
    """
    out: list[str] = []
    for i in ids:
        b = blocks.get(i)
        if b is None:
            out.append(i)
            continue
        for h in blocks.values():
            if h["kind"] == "subsection" and h["text"] == b["subsection"] and h["idx"] < b["idx"]:
                if h["id"] not in out:
                    out.append(h["id"])
        if "p000" not in out:
            out.append("p000")       # the order's title names the issuing unit
        if i not in out:
            out.append(i)
    return out


def main() -> int:
    blocks = {b["id"]: b for b in segment(DOC)}
    bad: list[str] = []

    def check(where: str, row: dict, ids: list[str]) -> None:
        corpus = " ".join(" ".join(blocks[i]["text"].lower().split()) for i in ids if i in blocks)
        for i in ids:
            if i not in blocks:
                bad.append(f"{where}: cites {i}, which is not a block of the document")
        for field, val in row.items():
            if not isinstance(val, str) or not val.strip():
                continue
            if field in ("Task", "RelatedToPuropse", "AreaType"):
                continue           # derived codes and classifications, not quotations
            needle = " ".join(val.lower().split())
            if needle not in corpus:
                bad.append(f"{where}.{field}: {val[:60]!r} is not in {ids}")

    rec = template()
    rec["schema_version"] = "opord_db_v2"
    rec["MetaData"] = META[0]
    check("MetaData", META[0], META[1])
    prov = {"MetaData": {"cited": META[1], "blocks": META[1]}}
    for table, rows in GOLD.items():
        rec[table] = [r for r, _ in rows]
        prov[table] = []
        for n, (row, ids) in enumerate(rows):
            full = _expand(blocks, ids)
            check(f"{table}[{n}]", row, full)
            prov[table].append({"row": n, "cited": ids, "blocks": full})

    if bad:
        print("Gold does not match the document:")
        for b in bad:
            print("  -", b)
        return 1

    ok, errors, warnings = validate(rec)
    if not ok:
        print("Gold is not schema-valid:")
        for e in errors:
            print("  -", e)
        return 1

    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    PROV.write_text(json.dumps({"doc_id": "OO33_unprotected", "rows": prov, "unmapped": UNMAPPED},
                               ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    counts = ", ".join(f"{t}={len(rec[t]) if isinstance(rec[t], list) else 1}" for t in tables())
    print(f"gold written: {OUT.relative_to(ROOT)}")
    print(f"  {counts}")
    print(f"  schema-valid, {len(warnings)} warning(s)")
    for w in warnings:
        print("   warn:", w)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
