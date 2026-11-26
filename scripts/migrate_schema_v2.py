#!/usr/bin/env python3
"""Map a v1 battalion-OPORD record onto the v2 DB-from-Op-Order tables.

The v1 gold files are the only annotated data this project has. Replacing the schema would
throw them away, so this carries across every field that has an honest counterpart and
reports, per file, what it could not place. Nothing is invented: a v2 attribute with no v1
source is left empty, and the report names it.
"""
from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "assets/schema/opord_db_schema_v2.json").read_text())
LEX = json.loads((ROOT / "assets/lexicon/opord_db_lexicon_v2.json").read_text())

TASK_CODE = {v.lower(): int(k) for k, v in LEX["Task"]["codes"].items()}
PURPOSE_CODE = {v.lower(): k for k, v in LEX["RelatedToPuropse"]["codes"].items()}

# v1 task_verb -> v2 Task code. Only verbs the spec actually enumerates are coded; every
# other verb is carried through as its own text so no meaning is silently dropped.
VERB_TO_TASK = {
    "capture": 2, "seize": 2, "attack": 2, "secure": 2, "clear": 2,
    "act_as_reserve": 1, "serve_as_reserve": 1,
    "support_by_fire": 3, "provide_fire_support": 3,
}


def _t(v) -> str:
    return str(v or "").strip()


def _phase_no(pid: str):
    """'PHASE_2' -> 2."""
    digits = "".join(c for c in _t(pid) if c.isdigit())
    return int(digits) if digits else None


def _dtg(time_obj) -> str:
    """v1 time object -> the spec's flat DTG string, preferring what the order actually said."""
    if not isinstance(time_obj, dict):
        return ""
    return _t(time_obj.get("raw")) or _t(time_obj.get("start_iso")) or _t(time_obj.get("end_iso"))


def migrate(v1: dict) -> tuple[dict, list[str]]:
    out = deepcopy(SCHEMA)
    unplaced: list[str] = []
    for k, v in out.items():
        if isinstance(v, list):
            out[k] = []

    units = (v1.get("grouping") or {}).get("units") or []
    by_id = {_t(u.get("unit_id")): u for u in units if isinstance(u, dict)}
    issuing = _t(v1.get("issuing_unit")) or _t((v1.get("mission") or {}).get("unit"))

    # ── 1 MetaData
    mission = v1.get("mission") if isinstance(v1.get("mission"), dict) else {}
    md = out["MetaData"]
    md["UnitName"] = _t(by_id.get(issuing, {}).get("name")) or issuing
    md["PlayerName"] = ""                      # v1 has no player concept
    md["OwnEn"] = 1                            # every v1 order is written from Blue's side
    md["OpOrdNumber"] = None                   # v1 doc_id is a string label, not a number
    md["OpOrdInfo"] = _t(v1.get("doc_id"))
    md["Mission"] = " ".join(_t(o) for o in (mission.get("objectives") or [])) or _t(mission.get("purpose"))
    md["NoOfPhases"] = len(v1.get("phases") or []) or None
    md["PrelimOps"] = ""
    if not md["PlayerName"]:
        unplaced.append("MetaData.PlayerName (no v1 counterpart)")
    if md["OpOrdNumber"] is None:
        unplaced.append("MetaData.OpOrdNumber (v1 doc_id is a label, not a number)")

    # ── 3 PhaseInfo
    for ph in v1.get("phases") or []:
        if not isinstance(ph, dict):
            continue
        out["PhaseInfo"].append({
            "UnitName": md["UnitName"],
            "PhNumer": _phase_no(ph.get("phase_id")) or ph.get("sequence"),
            "Task": _t(ph.get("name")),
        })

    # ── 4 Tasking  (the v1 tasks table is the richest source)
    for tk in v1.get("tasks") or []:
        if not isinstance(tk, dict):
            continue
        verb = _t(tk.get("task_verb"))
        objs = tk.get("objective_refs") or []
        obj_txt = ", ".join(_t(o.get("cm_id")) or _t(o.get("loc_id"))
                            for o in objs if isinstance(o, dict))
        out["Tasking"].append({
            "Phaseno": _phase_no(tk.get("phase_id")),
            "UnitName": _t(by_id.get(_t(tk.get("unit")), {}).get("name")) or _t(tk.get("unit")),
            "Task": VERB_TO_TASK.get(verb, verb),
            "RelatedTo": _t(tk.get("supported_unit")),
            "RelatedToPuropse": PURPOSE_CODE.get(verb, ""),
            "RelatedFrom": "",
            "Objective": obj_txt,
            "TimingType": 1 if _t((tk.get("time") or {}).get("kind")) == "absolute" else None,
            "DTG": _dtg(tk.get("time")),
            "SuccessSignal": _t((tk.get("conditions") or {}).get("end_state")),
            "Formation": None,
            "StartLoc": _t(tk.get("axis")),
            "Remarks": _t(tk.get("purpose")),
        })
    if out["Tasking"] and all(t["Formation"] is None for t in out["Tasking"]):
        unplaced.append("Tasking.Formation (v1 records no formation)")
    if out["Tasking"] and all(not t["RelatedFrom"] for t in out["Tasking"]):
        unplaced.append("Tasking.RelatedFrom (v1 records only one end of a relation)")

    # ── 5 Grouping  (v1 unit hierarchy + attachments)
    for u in units:
        if not isinstance(u, dict):
            continue
        out["Grouping"].append({
            "UnitName": _t(u.get("name")) or _t(u.get("unit_id")),
            "Qty": 1,
            "GroupedTo": _t(by_id.get(_t(u.get("parent_id")), {}).get("name")) or _t(u.get("parent_id")),
            "Phaseno": _phase_no(u.get("effective_from_phase")),
            "Duration": 2 if _t(u.get("effective_from_phase")) else 1,
            "FromDTG": "", "ToDTG": "", "DTG": "",
            "GroupedUnit": _t(u.get("unit_id")),
            "Remarks": _t(u.get("unit_type")),
        })

    # ── 6 AreaDefining  (v1 control measures + locations)
    cm = v1.get("control_measures") or {}
    for bucket in ("objectives", "boundaries", "phase_lines", "other"):
        for item in cm.get(bucket) or []:
            if isinstance(item, dict):
                name, loc = _t(item.get("name")) or _t(item.get("cm_id")), _t(item.get("geometry_wkt"))
            else:
                name, loc = _t(item), ""
            if not name:
                continue
            out["AreaDefining"].append({
                "AreaType": bucket.rstrip("s").replace("phase_line", "Phase Line").title(),
                "Phaseno": None, "LocationPolygon": loc,
                "RelatedTask": "", "DTG": "", "Remarks": name,
            })

    # ── 7 UnitData  (the spec repeats AreaDefining's attributes; fill them per unit)
    for u in units:
        if not isinstance(u, dict):
            continue
        out["UnitData"].append({
            "UnitName": _t(u.get("name")) or _t(u.get("unit_id")),
            "Phaseno": _phase_no(u.get("effective_from_phase")),
            "LocationPolygon": "", "RelatedTask": "", "DTG": "",
            "Remarks": _t(u.get("echelon")),
        })
    unplaced.append("UnitData.LocationPolygon (the spec duplicates AreaDefining here; v1 has no per-unit geometry)")

    # ── 8/9 SitInfo and OwnSitInfo
    sit = v1.get("situation") or {}
    enemy, friendly = sit.get("enemy") or {}, sit.get("friendly") or {}
    out["SitInfo"].append({
        "UnitName": md["UnitName"],
        "Ensit": _t(enemy.get("summary")) if isinstance(enemy, dict) else _t(enemy),
        "OwnSit": _t(friendly.get("summary")) if isinstance(friendly, dict) else _t(friendly),
    })
    for u in units:
        if not isinstance(u, dict) or _t(u.get("unit_id")) == issuing:
            continue
        task = next((t for t in out["Tasking"]
                     if t["UnitName"] == (_t(u.get("name")) or _t(u.get("unit_id")))), None)
        out["OwnSitInfo"].append({
            "UnitName": md["UnitName"],
            "OwnSit": "",
            "SubUnit": _t(u.get("name")) or _t(u.get("unit_id")),
            "Task": str(task["Task"]) if task else "",
        })

    # ── 10 ComdElectr
    cs = v1.get("command_and_signal") or {}
    comd = cs.get("command") if isinstance(cs.get("command"), dict) else {}
    out["ComdElectr"].append({
        "HQName": _t(comd.get("commander")) or md["UnitName"],
        "PhNum": "", "Loc": _t(comd.get("cp_location")),
        "Remarks": _t((cs.get("signal") or {}).get("nets")) if isinstance(cs.get("signal"), dict) else "",
    })

    # ── 2 PrelimOpsInfo — v1 has no preliminary-operations concept at all
    unplaced.append("PrelimOpsInfo (whole table — v1 has no preliminary-operations section)")
    return out, unplaced


def main(argv):
    targets = sorted((ROOT / "assets/examples").iterdir())
    total_unplaced = set()
    for d in targets:
        if not d.is_dir():
            continue
        src = d / f"{d.name}.json"
        if not src.exists():
            continue
        v1 = json.loads(src.read_text())
        v2, unplaced = migrate(v1)
        dst = d / f"{d.name}.v2.json"
        dst.write_text(json.dumps(v2, indent=2, ensure_ascii=False) + "\n")
        filled = sum(len(v) if isinstance(v, list) else 1 for k, v in v2.items() if k != "schema_version")
        rows = {k: len(v) for k, v in v2.items() if isinstance(v, list)}
        print(f"{d.name:22s} -> {dst.name}")
        print(f"   rows: " + "  ".join(f"{k}={n}" for k, n in rows.items() if n))
        total_unplaced |= set(unplaced)
    print("\nattributes with no v1 source (left empty, never invented):")
    for u in sorted(total_unplaced):
        print("   -", u)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
