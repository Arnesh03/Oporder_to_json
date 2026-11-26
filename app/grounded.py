"""Span-grounded extraction into the ten DB-from-Op-Order tables.

The ten-passes-over-the-whole-order design (app/table_agents.py) asks one question of a
4-billion-parameter model ten times: "read this entire order and return a table". It scores
80.7% mean F1 and 48.0% field accuracy, and the two tables it does worst on fail in the same
way — it invents rows that no paragraph supports (AreaDefining emitted 13 rows against 7 gold)
and it fills coded fields by guessing.

This module takes the opposite stance. An Op Order is not free prose: its outline is a grammar.
"Phase 1. Capture Kigali North by 0100 hrs 11 Feb 2025" sitting under "A Company > Tasks" states
the unit in the heading, the phase in the line's own prefix, the action in its verb and the time
in a form a regular expression reads exactly. None of that needs a model, and a model is the
worst available tool for it. What does need a model is the open vocabulary: which words name the
objective, where one sentence holds two tasks, how a paragraph of situation prose divides into
formations and their tasks.

So the pipeline is three stages, in this order:

  1. PARSE.    Segment the order into paragraphs with their heading path (app/doc_blocks.py) and
               route each group of sibling paragraphs to the tables its position can feed.
  2. PROPOSE.  Per (group, table), ask the model only for the free-text fields, over that group's
               paragraphs alone — a prompt of a few hundred characters instead of the whole
               order — and require it to name the paragraph each row came from.
  3. VERIFY.   Every value the model returns must occur in the paragraph it cited, or it is
               dropped. Coded, numeric and time fields are then computed from that paragraph.
               A field nothing supports stays empty, which is the specification's own stance.

The result of stage 3 is also the provenance: because each value was accepted only by being
found in a paragraph, the pipeline can say, for every cell of every table, which paragraph of
the order it came from — and which paragraphs produced nothing.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Iterable

from . import dtg as dtg_grammar
from .doc_blocks import groups as group_blocks, segment
from .llm_client import _chat
from .logger import get_logger
from .schema_v2 import lexicon, row_template, tables, template, validate

logger = get_logger("grounded")

# ── normalisation ─────────────────────────────────────────────

def norm(s: Any) -> str:
    return " ".join(str(s or "").lower().split())


def _squash(s: str) -> str:
    """Normalised to the point where only letters and digits remain, for a containment test
    that survives punctuation and the order's irregular spacing."""
    return re.sub(r"[^a-z0-9]+", "", norm(s))


def contains(haystack: str, needle: str) -> bool:
    n, h = _squash(needle), _squash(haystack)
    return bool(n) and n in h


def _toks(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm(s))


def subsequence(haystack: str, needle: str) -> bool:
    """Every word of `needle`, in order, somewhere in `haystack`.

    A clause lifted out of a sentence is often not contiguous in it: "induct 223 Armoured
    Brigade to a Projection Area" yields the task "induct to a Projection Area", which drops the
    unit in the middle. Requiring a contiguous match would reject that correct answer, while
    requiring only the same words would accept a reordered one. An order-preserving subsequence
    accepts the first and rejects the second, and still makes inventing a word impossible.
    """
    hay, need = _toks(haystack), _toks(needle)
    if not need:
        return False
    i = 0
    for t in need:
        while i < len(hay) and hay[i] != t:
            i += 1
        if i >= len(hay):
            return False
        i += 1
    return True


# ── the order's grammar ───────────────────────────────────────

_PHASE_RE = re.compile(r"^\s*phase\s*[-–]?\s*(\d+)\s*[.:)]?", re.I)
_PRELIM_RE = re.compile(r"^\s*prelim(?:inary)?\s+op(?:eration)?s?\s*[.:)]?", re.I)
_QTY_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
              "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_QTY_RE = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|one|\d+)\s*(?:x|×)\s", re.I)
_UNIT_RE = re.compile(
    r"\b((?:\d+\s+)?(?:[A-Z][A-Za-z]*\s+)*?"
    r"(?:Compan(?:y|ies)|Coys?|Platoons?|Pl|Battalions?|Bns?|Brigades?|Bdes?"
    r"|Divisions?|Divs?|Regiments?|Regts?|Corps))\b")

# The specification's three Task codes, matched on what a line's action STARTS with. Anything
# else is written as text: Task is an open set, so a verb the specification does not list is
# recorded rather than forced into a code that would be false.
_TASK_CODES = [
    ("provide firebase", 3), ("firebase", 3), ("support by fire", 3), ("fire support", 3),
    ("act as reserve", 1), ("in reserve", 1), ("as reserve", 1), ("reserve", 1),
    ("be prepared to reinforce", 1),
    ("capture", 2), ("seize", 2), ("clear and secure", 2), ("secure", 2), ("attack", 2),
]
_LEAD_STRIP = re.compile(
    r"^(?:be\s+prepared\s+to\s+|bpt\s+|will\s+|to\s+|coevally,?\s+|subsequently,?\s+)", re.I)
# "A and B companies will capture North and East" — the action is the verb after the subject, and
# reading the first word of the line instead returns "a", which is not a task.
_SUBJECT_RE = re.compile(r"^.*?\b(?:will|is\s+to|are\s+to|shall)\s+", re.I | re.S)
_VERB_STOP = {"the", "a", "an", "to", "be", "will", "is", "are", "and", "not", "no", "for", "of",
              "prepared", "prepare", "bpt"}


_LABEL_RE = re.compile(r"^\s*(?:grouping|tasks?|mission|general)\s*[.:)]\s*", re.I)


def strip_prefix(text: str) -> str:
    """A line without its label: 'Phase 1. Capture Kigali North' -> 'Capture Kigali North',
    'Grouping. Orders later.' -> 'Orders later'."""
    out = _PHASE_RE.sub("", text, count=1)
    out = _PRELIM_RE.sub("", out, count=1)
    out = _LABEL_RE.sub("", out, count=1)
    return out.strip(" .\t")


_PHASE_ANY = re.compile(r"\b(?:for|in|during|of|at)\s+phase\s*[-–]?\s*(\d+)"
                        r"|\bphase\s*[-–]?\s*(\d+)\b", re.I)
# A paragraph that says the order will say something later, or that names what a section is going
# to contain, states no value. It is routed like its neighbours and then produces nothing, which
# is a different outcome from being unroutable and is reported as such.
DEFERRED = re.compile(
    r"\b(?:will\s+be\s+discussed|to\s+be\s+discussed|orders?\s+later|will\s+contain\s+details"
    r"|details\s+of\s*$|discussed\s+separately|as\s+in\s+sketch|to\s+be\s+(?:issued|promulgated))",
    re.I)


def phase_mentioned(text: str) -> int | None:
    """A phase named inside the line rather than at its head: "FOO for Phase 1 only",
    "capture OBJ RIVERFORD during PHASE 1"."""
    m = _PHASE_ANY.search(text or "")
    return int(m.group(1) or m.group(2)) if m else None


def phase_of(text: str) -> int | None:
    m = _PHASE_RE.match(text or "")
    return int(m.group(1)) if m else None


def dtg_of(text: str) -> tuple[str, int | None]:
    """(the date-time group as the order writes it, TimingType), or ("", None).

    Every DTG-typed attribute is filled from this, so the grammar lives in app/dtg.py and all of
    them recognise the same set of forms. TimingType 2 is the specification's NB — an earliest
    start, which is a different instruction from a deadline and is coded as one.
    """
    found = dtg_grammar.first(text or "")
    if not found:
        return "", None
    return found.labelled, found.timing_type


def dtg_span(text: str) -> tuple[str, str]:
    """(FromDTG, ToDTG) where the line states a period rather than an instant."""
    a, b = dtg_grammar.span(text or "")
    return (a.text if a else ""), (b.text if b else "")


def task_code(text: str) -> int | str:
    """The listed code for a line's action, or the action as a word when none is listed."""
    head = norm(strip_prefix(text))
    head = _SUBJECT_RE.sub("", head, count=1).strip() or head
    head = _LEAD_STRIP.sub("", head).strip()
    # "Prepare and demolish bridge at Berm" is one demolition task, not a preparation task.
    head = re.sub(r"^(?:prepare|prepared)\s+and\s+", "", head)
    for phrase, code in _TASK_CODES:
        if head.startswith(phrase):
            return code
    for tok in head.split():
        tok = "".join(c for c in tok if c.isalpha())
        if len(tok) > 1 and tok not in _VERB_STOP:
            return tok
    return ""


# "A and B companies", "A, B and C Coys" — one phrase naming several units, which an order uses
# whenever they share a task. The type word is plural, so the pattern that matches a single unit
# cannot see them, and its qualifier cannot cross the lowercase "and" between the designators.
_COORDINATED = re.compile(
    r"\b([A-Z](?:\s*,\s*[A-Z])*\s*(?:,\s*)?(?:and|&)\s*[A-Z])\s+"
    r"(compan(?:y|ies)|coys?|platoons?|pls?|battalions?|bns?)\b", re.I)
_SINGULAR = {"companies": "Company", "company": "Company", "coys": "Coy", "coy": "Coy",
             "platoons": "Platoon", "platoon": "Platoon", "pls": "Pl", "pl": "Pl",
             "battalions": "Battalion", "battalion": "Battalion", "bns": "Bn", "bn": "Bn"}


def _coordinated_units(text: str) -> list[str]:
    out: list[str] = []
    for m in _COORDINATED.finditer(text or ""):
        parts = (x.strip() for x in re.split(r"[,&]|\band\b", m.group(1), flags=re.I))
        letters = [x for x in parts if len(x) == 1 and x.isupper()]
        kind = _SINGULAR.get(m.group(2).lower(), m.group(2))
        out.extend(f"{letter} {kind}" for letter in letters)
    return out


def units_in(text: str) -> list[str]:
    """Unit designations named in a span of text, in the order they appear.

    A match that begins inside a hyphenated word is not one: "Easy-Level Battalion OPORD" is a
    document title, and reading "Level Battalion" out of it made that title the issuing unit.
    """
    seen, out = set(), []
    src = text or ""
    for name in _coordinated_units(src):
        if norm(name) not in seen:
            seen.add(norm(name))
            out.append(name)
    for m in _UNIT_RE.finditer(src):
        if m.start() and src[m.start() - 1] == "-":
            continue
        name = " ".join(m.group(1).split())
        # "B Companies" is the tail of the coordinated phrase already expanded above, and the
        # same unit as the "B Company" that expansion produced, so it is not a second unit.
        if norm(name) in seen or any(same_unit(name, x) for x in out):
            continue
        seen.add(norm(name))
        out.append(name)
    return out


def qty_of(text: str) -> int | None:
    m = _QTY_RE.search(text or "")
    if not m:
        return None
    tok = m.group(1).lower()
    return _QTY_WORDS.get(tok, int(tok) if tok.isdigit() else None)


def duration_of(text: str) -> int | None:
    """Duration 1 = Full, 2 = Phase. Only where the order says so."""
    t = norm(text)
    if "entire duration" in t or "all phases" in t or "throughout" in t or "duration of operations" in t:
        return 1
    if _PHASE_RE.match(text or "") or re.search(r"for\s+phase\s*\d+\s*(only)?", t):
        return 2
    return None


# Abbreviation and number, normalised together: "B Companies" from a coordinated subject and
# "B Company" from the rows it should attach to are one unit.
_UNIT_ALIAS = {
    "coy": "company", "coys": "company", "companies": "company",
    "bn": "battalion", "bns": "battalion", "battalions": "battalion",
    "pl": "platoon", "pls": "platoon", "platoons": "platoon",
    "bde": "brigade", "bdes": "brigade", "brigades": "brigade",
    "regt": "regiment", "regts": "regiment", "regiments": "regiment",
    "div": "division", "divs": "division", "divisions": "division",
    "sqn": "squadron", "bty": "battery", "det": "detachment", "dets": "detachment",
    "inf": "infantry", "armd": "armoured", "mech": "mechanized",
}


def same_unit(a: str, b: str) -> bool:
    key = lambda s: frozenset(_UNIT_ALIAS.get(t, t)                       # noqa: E731
                              for t in re.findall(r"[a-z0-9]+", norm(s)))
    ka, kb = key(a), key(b)
    return bool(ka) and bool(kb) and (ka <= kb or kb <= ka)


# Tables that no routing decision gates.
#
# `_area_defining` and `_unit_data` run once over the finished record rather than per routed
# group: an area exists because a Tasking row named it, and a unit exists because the order gave
# it a heading. Routing a paragraph to either is a no-op, so they are excluded when the router is
# trained or scored — otherwise the metric credits and blames decisions that were never made.
DERIVED_TABLES = ("AreaDefining", "UnitData")


def routable_tables() -> list[str]:
    """The tables a routing decision actually controls."""
    return [t for t in tables() if t not in DERIVED_TABLES]


# ── routing: where a paragraph sits decides what it can feed ──

# Headings the order uses to structure itself, as opposed to headings that name a unit.
#
# Each alternative is closed with a lookahead rather than left open: "command" written as a bare
# prefix also matches "Commando Platoon", which is a unit, and silently dropped it from UnitData.
_STRUCTURAL = re.compile(
    r"^\s*(?:general|coordinating|coordination|co-ordination|execution|mission|situation"
    r"|service\s+support|administration|concept|sustainment|command|signal)(?![a-z])", re.I)

def route(group: dict) -> list[str]:
    """Which tables this group of paragraphs can feed.

    `OPORD_ROUTER` selects how the decision is made: "rules" (the default, the table below),
    "neural" (the trained router in app/neural_router.py) or "union" (every table either
    proposes). The rules stay the default until the learned router beats them on a document
    neither has seen — scripts/train_router.py measures exactly that.
    """
    mode = os.getenv("OPORD_ROUTER", "rules").strip().lower()
    by_rule = _route_rules(group)
    if mode == "rules":
        return by_rule
    try:
        from .neural_router import route_for_group
        learned = route_for_group(group)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("learned router unavailable (%s); falling back to the rules", exc)
        return by_rule
    if mode == "neural":
        return learned
    return sorted(set(by_rule) | set(learned), key=lambda t: (tables().index(t)))


def _route_rules(group: dict) -> list[str]:
    sec, sub, lbl = norm(group["section"]), norm(group["subsection"]), norm(group["label"])
    if sec.startswith("situation"):
        if sub.startswith("enemy"):
            return ["SitInfo"]
        if sub.startswith("own") or sub.startswith("friendly"):
            return ["SitInfo", "OwnSitInfo"]
        if sub.startswith("higher"):
            return ["OwnSitInfo"]
        if sub.startswith("civil") or sub.startswith("assumption") or sub.startswith("constraint"):
            return []
        return ["SitInfo"]
    if sec.startswith("mission"):
        return ["MetaData", "AreaDefining"]
    if sec.startswith("execution"):
        if sub.startswith("general") or sub.startswith("concept"):
            return ["MetaData", "PhaseInfo", "PrelimOpsInfo", "Tasking"]
        if lbl.startswith("grouping"):
            return ["Grouping"]
        if lbl.startswith("task"):
            return ["Tasking"]
        if sub.startswith("coordinat") or sub.startswith("co-ordinat"):
            # It fills no table of its own, but it is where this format states the times, which
            # the tasking rows need.
            return ["Tasking"]
        # A heading under EXECUTION that names a unit introduces that unit's tasks, whether or
        # not the order also labels them "Tasks." — which the five-paragraph format does not.
        if units_in(group["subsection"]) and not _STRUCTURAL.match(group["subsection"]):
            return ["Tasking"]
        return []                      # a unit heading whose content the order defers
    if re.match(r"command(?![a-z])|signal(?![a-z])", sec):
        return ["ComdElectr"]
    return []                          # terrain, coordination instructions, administration


# ── stage 2: ask the model only for the free text ─────────────

# Per table, the fields a model is asked to read. Everything else in the row is computed, which
# is both more accurate and the reason these prompts are short.
ASK = {
    "Tasking":       [("Objective", "the place or thing this task is to achieve, copied exactly "
                                    "as the line writes it (e.g. \"Kigali North\", \"bridge at Berm\"); "
                                    "\"\" if the line names none"),
                      ("SuccessSignal", "the stated signal or condition for success; usually \"\""),
                      ("StartLoc", "a grid reference or named start point, if the line gives one")],
    "Grouping":      [("UnitName", "the element being attached, copied from the line without the "
                                   "phase label and without any bracketed aside "
                                   "(e.g. \"Artillery FOO\", \"BFSR detachment\")")],
    "PrelimOpsInfo": [("PrelimOps", "one preliminary operation, as a verb phrase copied from the "
                                    "line (e.g. \"establish roadblock at Area Flat\")"),
                      ("TaskedUnit", "the unit ordered to carry it out")],
    "OwnSitInfo":    [("SubUnit", "the friendly formation named, copied exactly"),
                      ("Task", "that formation's task, copied from the sentence")],
    "ComdElectr":    [("HQName", "the headquarters named, if the order names one"),
                      ("PhNum", "the phase it applies to"),
                      ("Loc", "its location, if the order gives one")],
}

_PROMPT = """You are reading ONE part of a military Operation Order and filling ONE database table.

{context}TABLE: {table} — {rows}

FIELDS to read:
{fields}

RULES
  Copy every value exactly as the paragraph writes it. Do not rephrase, expand or abbreviate.
  If the paragraph does not state a field, return "" for it. An empty field is a correct answer;
  a plausible value the paragraph does not contain is a wrong answer.
  Name the paragraph each row came from in "src". Never invent a paragraph id.

PARAGRAPHS
{text}

Return JSON only: {{"rows": [{{"src": "<paragraph id>", {keys}}}]}}"""

_ROWS_DOC = {
    "Tasking": "one row per paragraph that gives this unit a task",
    "Grouping": "one row per element attached to this unit",
    "PrelimOpsInfo": "one row per preliminary operation the paragraph states — a sentence joined "
                     "by \"and\" states two",
    "OwnSitInfo": "one row per friendly formation whose task the paragraph states",
    "ComdElectr": "one row per headquarters the paragraph names; none, if it names none",
}


def _ask(group: dict, table: str) -> list[dict]:
    fields = ASK[table]
    ctx = f"THIS PART OF THE ORDER: {group['path']}\n" if group.get("path") else ""
    if group.get("subsection") and group.get("label"):
        ctx += f"UNIT IT BELONGS TO: {group['subsection']}\n"
    prompt = _PROMPT.format(
        context=ctx, table=table, rows=_ROWS_DOC.get(table, "one row per fact stated"),
        fields="\n".join(f"  {f}: {d}" for f, d in fields),
        text=group["text"],
        keys=", ".join(f'"{f}": ""' for f, _ in fields))
    t0 = time.time()
    raw = _chat([{"role": "user", "content": prompt}])
    try:
        txt = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
        try:
            obj = json.loads(txt)
        except json.JSONDecodeError:
            obj = json.loads(re.search(r"[\[{].*[\]}]", txt, re.S).group(0))
    except Exception as exc:                                        # noqa: BLE001
        logger.warning("%s / %s: unparsable reply (%s)", group["path"], table, exc)
        return []
    rows = obj.get("rows") if isinstance(obj, dict) else obj
    if isinstance(rows, dict):
        rows = [rows]
    out = [r for r in (rows or []) if isinstance(r, dict)]
    logger.info("  ask %-14s %-46s %4.1fs -> %d row(s)", table, group["path"][:46],
                time.time() - t0, len(out))
    return out


# ── stage 3: verify every value against the paragraph it cites ─

class Cell:
    """One accepted value and where it came from."""
    __slots__ = ("table", "row", "field", "value", "block", "how")

    def __init__(self, table, row, field, value, block, how):
        self.table, self.row, self.field, self.value = table, row, field, value
        self.block, self.how = block, how

    def as_dict(self) -> dict:
        return {"table": self.table, "row": self.row, "field": self.field,
                "value": self.value, "block": self.block, "how": self.how}


class Builder:
    """Accumulates rows and the provenance of every cell in them."""

    def __init__(self, blocks: list[dict]):
        self.blocks = {b["id"]: b for b in blocks}
        self.rec = template()
        self.rec["schema_version"] = "opord_db_v2"
        self.cells: list[Cell] = []
        self.rejected: list[dict] = []

    def _accept(self, table: str, idx: int, field: str, value: Any, block: str, how: str) -> None:
        if value in (None, ""):
            return
        self.cells.append(Cell(table, idx, field, value, block, how))

    def put(self, table: str, row: dict, prov: dict[str, tuple[str, str]]) -> int:
        """Add a row. `prov` maps each filled field to (block id, how it was obtained)."""
        target = self.rec[table]
        if isinstance(target, dict):
            target.update(row)
            idx = 0
        else:
            target.append(row)
            idx = len(target) - 1
        for field, value in row.items():
            if value in (None, ""):
                continue
            block, how = prov.get(field, (prov.get("*", ("", "derived"))[0], "derived"))
            self._accept(table, idx, field, value, block, how)
        return idx

    def source_of(self, table: str, row: int, field: str, fallback: str = "") -> str:
        """The paragraph an already-accepted cell was read from.

        A table derived from another one copies values out of it, and each value has to keep the
        citation it was accepted with — the row it sits in is not necessarily where it came from.
        """
        return next((c.block for c in self.cells
                     if c.table == table and c.row == row and c.field == field), fallback)

    def reject(self, table: str, field: str, value: Any, block: str, why: str) -> None:
        self.rejected.append({"table": table, "field": field, "value": value,
                              "block": block, "why": why})

    def verified(self, table: str, field: str, value: Any, block_ids: Iterable[str],
                 mode: str = "contains") -> tuple[Any, str]:
        """A model-proposed value, kept only if some cited paragraph actually supports it.

        `mode` is "contains" for a value that should appear verbatim — a name, a place, a time —
        and "subseq" for a clause lifted out of a longer sentence.
        """
        if not isinstance(value, str) or not value.strip():
            return "", ""
        test = contains if mode == "contains" else subsequence
        ids = list(block_ids)
        for bid in ids:
            b = self.blocks.get(bid)
            if b and test(b["text"], value):
                return " ".join(value.split()), bid
        self.reject(table, field, value, next(iter(ids), ""),
                    f"not supported by the cited paragraph ({mode})")
        return "", ""


# ── the ten tables ────────────────────────────────────────────

def _front_matter(B: Builder, blocks: list[dict]) -> None:
    """The order's title names the issuing unit, and is the only reference it gives itself."""
    title = next((b for b in blocks if b["idx"] == 0), None)
    if not title:
        return
    md = B.rec["MetaData"]
    name = re.sub(r"\s+(?:op(?:eration)?s?\s+)?orders?$", "", title["text"], flags=re.I).strip()
    ref = title["text"]
    # "Document ID: BN_OPORD_EASY_1 Echelon: Battalion Operation Name: OPERATION RIVER GATE"
    for b in blocks[:4]:
        m = re.search(r"\bdocument\s*id\s*[:\-]\s*([^\s]+)", b["text"], re.I)
        if m:
            ref, title = m.group(1), b
            break
        m = re.search(r"\boperation\s+name\s*[:\-]\s*(.+?)(?:\s{2,}|$)", b["text"], re.I)
        if m:
            ref, title = m.group(1).strip(), b
            break
    # The issuing unit. The mission sentence states it in every order in this corpus — "12
    # Infantry Battalion and attached troops will capture Kigali", "12 Infantry Battalion attacks
    # to capture the village of RIVERFORD" — so it is read from there first. A title is only a
    # title: "1. Easy-Level Battalion OPORD (Text)" names no unit.
    hit = next((b for b in blocks
                if norm(b["section"]).startswith("mission") and units_in(b["text"])), None)
    if hit:
        name, title = units_in(hit["text"])[0], hit
    elif not units_in(name):
        name = name or title["text"]
    md["UnitName"] = name
    md["OpOrdInfo"] = ref
    md["OwnEn"] = 1           # an own-forces order; the specification codes Blue as 1
    B._accept("MetaData", 0, "UnitName", name, title["id"], "rule")
    B._accept("MetaData", 0, "OpOrdInfo", ref, title["id"], "rule")
    B._accept("MetaData", 0, "OwnEn", 1, title["id"], "derived")
    m = re.search(r"\b(?:op\s*o|opord|order)\s*(?:no\.?|number)?\s*(\d+)\b", title["text"], re.I)
    if m:
        md["OpOrdNumber"] = int(m.group(1))
        B._accept("MetaData", 0, "OpOrdNumber", int(m.group(1)), title["id"], "rule")


def _mission(B: Builder, group: dict) -> None:
    md = B.rec["MetaData"]
    for b in group["blocks"]:
        if not md["Mission"]:
            md["Mission"] = b["text"]
            B._accept("MetaData", 0, "Mission", b["text"], b["id"], "rule")
            dtg, _ = dtg_of(b["text"])
            objective = _mission_objective(b["text"])
            if objective:
                row = row_template("AreaDefining")
                row.update({"AreaType": "Objective", "RelatedTask": task_name(b["text"]),
                            "DTG": dtg, "Remarks": objective})
                B.put("AreaDefining", row, {"*": (b["id"], "rule")})


_MISSION_OBJ = re.compile(r"\bwill\s+(?:\w+\s+){0,2}?(?:capture|seize|secure|attack|clear)\s+"
                          r"([A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*)*)", re.I)


def _mission_objective(text: str) -> str:
    m = _MISSION_OBJ.search(text)
    if not m:
        return ""
    # "capture Kigali, to include Kigal North, ..." — the objective is the name before the comma
    return m.group(1).split(",")[0].strip()


def task_name(text: str) -> str:
    code = task_code(text)
    if isinstance(code, int):
        return lexicon()["Task"]["codes"].get(str(code), "").lower()
    return str(code)


def _situation(B: Builder, enemy: list[dict], own: list[dict]) -> None:
    """SitInfo is one row: the enemy situation and the own situation, each as the order gives it.
    Both are whole paragraphs, so neither needs a model and neither can be ungrounded."""
    if not enemy and not own:
        return
    row = row_template("SitInfo")
    row["UnitName"] = B.rec["MetaData"].get("UnitName") or ""
    row["Ensit"] = " ".join(b["text"] for b in enemy)
    row["OwnSit"] = own[0]["text"] if own else ""
    prov = {"UnitName": ("p000", "rule")}
    if enemy:
        prov["Ensit"] = (enemy[0]["id"], "rule")
    if own:
        prov["OwnSit"] = (own[0]["id"], "rule")
    B.put("SitInfo", row, prov)


def _general(B: Builder, group: dict) -> None:
    """EXECUTION > General states how many phases there are, the preliminary operations, and
    what happens in each phase."""
    md = B.rec["MetaData"]
    for b in group["blocks"]:
        t = b["text"]
        n = re.search(r"\b(?:in|conducted in)\s+(one|two|three|four|five|\d+)\s+phases\b", t, re.I)
        if n and md.get("NoOfPhases") in (None, ""):
            val = _QTY_WORDS.get(n.group(1).lower(), None) or (int(n.group(1)) if n.group(1).isdigit() else None)
            if val:
                md["NoOfPhases"] = val
                B._accept("MetaData", 0, "NoOfPhases", val, b["id"], "rule")
        if _PRELIM_RE.match(t):
            md["PrelimOps"] = strip_prefix(t) + "."
            B._accept("MetaData", 0, "PrelimOps", md["PrelimOps"], b["id"], "rule")
        ph = phase_of(t)
        if ph is not None:
            row = row_template("PhaseInfo")
            row.update({"UnitName": md.get("UnitName") or "", "PhNumer": ph, "Task": task_code(t)})
            B.put("PhaseInfo", row, {"UnitName": ("p000", "rule"), "PhNumer": (b["id"], "rule"),
                                     "Task": (b["id"], "derived")})
    # An order that describes its phases in prose ("a single-phase attack (PHASE 1) to seize OBJ
    # RIVERFORD") numbers them inside the sentence rather than at the head of a line.
    if not B.rec["PhaseInfo"]:
        seen: dict[int, dict] = {}
        for b in group["blocks"]:
            if DEFERRED.search(b["text"]):
                continue
            n = phase_mentioned(b["text"])
            if n is not None and n not in seen:
                seen[n] = b
        for n, b in sorted(seen.items()):
            row = row_template("PhaseInfo")
            row.update({"UnitName": md.get("UnitName") or "", "PhNumer": n,
                        "Task": task_code(b["text"])})
            B.put("PhaseInfo", row, {"UnitName": ("p000", "rule"), "PhNumer": (b["id"], "rule"),
                                     "Task": (b["id"], "derived")})
    # A phase count the order never states, but which its own phase rows establish.
    if md.get("NoOfPhases") in (None, "") and B.rec["PhaseInfo"]:
        md["NoOfPhases"] = max(r["PhNumer"] for r in B.rec["PhaseInfo"] if r.get("PhNumer"))
        B._accept("MetaData", 0, "NoOfPhases", md["NoOfPhases"],
                  next((c.block for c in B.cells if c.table == "PhaseInfo" and c.field == "PhNumer"),
                       "p000"), "derived")


def _tasking(B: Builder, group: dict, asked: list[dict]) -> None:
    """One row per paragraph that states a task. The unit comes from the heading, the phase from
    the line (or from the nearest line above it that set one), the action, time and relation from
    the line's grammar; the model supplies only the objective and any success signal."""
    unit = group["subsection"] or B.rec["MetaData"].get("UnitName") or ""
    unit_block = _heading_id(B, unit)
    by_src: dict[str, dict] = {}
    for r in asked:
        src = str(r.get("src") or "").strip()
        if src in group["ids"]:
            by_src.setdefault(src, r)

    carried: int | None = None
    for b in group["blocks"]:
        text = b["text"]
        ph = phase_of(text)
        if ph is not None:
            carried = ph
        body = strip_prefix(text)
        if not body or DEFERRED.search(text):
            continue      # "Phase 1." alone labels what follows; a deferral states no task
        # "Purpose: to secure the river crossing" qualifies the task above it rather than adding
        # another one, so it extends that row instead of creating a second row for the same unit
        # and phase.
        if _QUALIFIER.match(body) and B.rec["Tasking"]:
            prev = B.rec["Tasking"][-1]
            if same_unit(prev.get("UnitName"), unit):
                prev["Remarks"] = f"{prev.get('Remarks') or ''} {text}".strip()
                B._accept("Tasking", len(B.rec["Tasking"]) - 1, "Remarks", prev["Remarks"],
                          b["id"], "rule")
                continue
        row = row_template("Tasking")
        prov: dict[str, tuple[str, str]] = {}

        row["UnitName"] = unit
        prov["UnitName"] = (unit_block, "heading")
        if carried is not None:
            row["Phaseno"] = carried
            prov["Phaseno"] = (b["id"] if ph is not None else _phase_setter(group, b), "rule")
        row["Task"] = task_code(text)
        prov["Task"] = (b["id"], "derived")
        dtg, timing = dtg_of(text)
        if dtg:
            row["DTG"], row["TimingType"] = dtg, timing
            prov["DTG"] = (b["id"], "rule")
            prov["TimingType"] = (b["id"], "derived")
        others = [u for u in units_in(body) if not same_unit(u, unit)]
        if len(others) == 1:
            row["RelatedTo"] = others[0]
            prov["RelatedTo"] = (b["id"], "rule")
            purpose = _purpose(body)
            if purpose:
                row["RelatedToPuropse"] = purpose
                prov["RelatedToPuropse"] = (b["id"], "derived")
        row["Remarks"] = text
        prov["Remarks"] = (b["id"], "rule")

        # The objective is a noun phrase in a fixed position: after the action verb, or after
        # "attack on". Where the line is written that way the line decides, because the model
        # abbreviates ("roadblock" for "roadblock at Flats") and sometimes answers with the verb
        # itself. The model is asked all the same, and answers for the lines no rule reaches.
        guess = _objective_rule(body)
        if guess and contains(text, guess):
            row["Objective"] = guess
            prov["Objective"] = (b["id"], "rule")

        proposed = by_src.get(b["id"], {})
        for field in ("Objective", "SuccessSignal", "StartLoc"):
            if row.get(field):
                continue
            value, src = B.verified("Tasking", field, proposed.get(field), [b["id"]])
            if field == "Objective" and value:
                value = _LEAD_VERB.sub("", value).strip(" .,")
                if not value or _squash(value) == _squash(str(task_code(text))):
                    value = ""        # the verb is not the objective
            if field == "StartLoc" and value and not _is_start_loc(value, text, row["Objective"]):
                B.reject("Tasking", "StartLoc", value, b["id"],
                         "the line states no start point; this is the objective or its timing")
                value = ""
            if value:
                row[field] = value
                prov[field] = (src, "model")
        B.put("Tasking", row, prov)


_PURPOSE = [(re.compile(r"\battack\b", re.I), "1"), (re.compile(r"\breserve\b", re.I), "2")]


_QUALIFIER = re.compile(r"^(?:purpose|intent|end\s*state|note|remarks?)\s*[:.]", re.I)


def _purpose(text: str) -> str:
    for rx, code in _PURPOSE:
        if rx.search(text):
            return code
    return ""


# A supporting task names the unit it supports before it names the ground: "Provide firebase to
# D Company attack on Kigali West". The objective is what follows "attack on", so that pattern is
# tried first — a scan that matches "firebase to ..." first swallows the rest of the line and
# never reaches it.
_OBJ_PATTERNS = (
    re.compile(r"\b(?:attack|advance|assault)\s+(?:on|to|towards|against)\s+(.+?)"
               r"(?:\s+by\b|[.,]|$)", re.I),
    re.compile(r"^(?:be\s+prepared\s+to\s+)?"
               r"(?:capture|seize|secure|establish|demolish|prepare\s+and\s+demolish|clear|occupy"
               r"|engage|destroy|block|screen|infiltrate\s+.*?\bto)\s+(.+?)"
               r"(?:\s+by\b|\s+if\b|\s+not\s+before\b|[.]|$)", re.I),
    re.compile(r"\b(?:firebase|fire\s+base|support)\s+(?:to|for)\s+(.+?)(?:\s+by\b|[.,]|$)", re.I),
)


def _objective_rule(body: str) -> str:
    for rx in _OBJ_PATTERNS:
        found = list(rx.finditer(body))
        if found:
            return " ".join(found[-1].group(1).split()).strip(" .,")
    return ""


# The specification types StartLoc as GRs: a grid reference, or a start point the line introduces
# as one. A place the line mentions as the objective is not a start point, and the model offered
# the objective here on three lines of OO33.
_GR_RE = re.compile(r"\b\d{4,6}\b|\b[A-Z]{2}\s?\d{4,6}\b")
_FROM_START = re.compile(r"\b(?:from|ex|out\s+of)\s+(.+?)(?:[.,]|$)", re.I)
_START_WORDS = re.compile(r"\b(?:start\s+line|sl|fup|forming\s+up|assembly\s+area|aa|firm\s+base|fb"
                          r"|line\s+of\s+departure|lod)\b", re.I)


def _is_start_loc(value: str, line: str, objective: str) -> bool:
    if objective and (contains(objective, value) or contains(value, objective)):
        return False
    if _GR_RE.search(value) or _START_WORDS.search(value):
        return True
    m = _FROM_START.search(line)
    return bool(m and contains(m.group(1), value))


def _phase_setter(group: dict, block: dict) -> str:
    """The paragraph above this one that set the phase, for a line that inherits it."""
    last = ""
    for b in group["blocks"]:
        if b["idx"] >= block["idx"]:
            break
        if phase_of(b["text"]) is not None:
            last = b["id"]
    return last or block["id"]


def _grouping(B: Builder, group: dict, asked: list[dict]) -> None:
    """One row per attached element. The receiving unit is the heading; the quantity, phase and
    duration are read from the line; the element's name is the one thing the model reads."""
    receiver = group["subsection"] or ""
    recv_block = _heading_id(B, receiver)
    by_src: dict[str, dict] = {}
    for r in asked:
        src = str(r.get("src") or "").strip()
        if src in group["ids"]:
            by_src.setdefault(src, r)

    for b in group["blocks"]:
        text = b["text"]
        body = strip_prefix(text)
        if norm(body) in ("", "orders later", "to be discussed", "will be discussed separately"):
            # The order defers this unit's grouping. That is a fact about the order, so the row is
            # kept with the deferral in Remarks and nothing invented in the other attributes.
            row = row_template("Grouping")
            row.update({"GroupedTo": receiver, "Remarks": text})
            B.put("Grouping", row, {"GroupedTo": (recv_block, "heading"), "Remarks": (b["id"], "rule")})
            continue
        row = row_template("Grouping")
        prov: dict[str, tuple[str, str]] = {"GroupedTo": (recv_block, "heading"),
                                            "Remarks": (b["id"], "rule")}
        row["GroupedTo"] = receiver
        row["Remarks"] = text

        # "Antitank Platoon. Detach two x ATGM detachments to Commando Platoon" names the element
        # between the verb and the receiver, and the sub-unit before it is the source, not the
        # thing attached. Where the line is built that way its grammar decides, not the model.
        detached = _detach_element(body)
        if detached:
            row["UnitName"], prov["UnitName"] = detached, (b["id"], "rule")
        else:
            name, src = B.verified("Grouping", "UnitName",
                                   by_src.get(b["id"], {}).get("UnitName"), [b["id"]])
            cleaned = _clean_element(name) if name else ""
            if cleaned:
                row["UnitName"], prov["UnitName"] = cleaned, (src, "model")
            else:
                guess = _element_rule(body)
                if guess:
                    row["UnitName"], prov["UnitName"] = guess, (b["id"], "rule")

        ph = phase_of(text)
        if ph is None:
            ph = phase_mentioned(text)       # "FOO for Phase 1 only"
        if ph is not None:
            row["Phaseno"], prov["Phaseno"] = ph, (b["id"], "rule")
        q = qty_of(text)
        if q is not None:
            row["Qty"], prov["Qty"] = q, (b["id"], "rule")
        d = duration_of(text)
        if d is not None:
            row["Duration"], prov["Duration"] = d, (b["id"], "derived")
        frm, to = dtg_span(text)
        if frm and to:
            # "attached from 0600Z to 1200Z 12 Apr 25" is a period, and the specification gives
            # Grouping its own pair of attributes for one.
            row["FromDTG"], prov["FromDTG"] = frm, (b["id"], "rule")
            row["ToDTG"], prov["ToDTG"] = to, (b["id"], "rule")
        else:
            dtg, _ = dtg_of(text)
            if dtg:
                row["DTG"], prov["DTG"] = dtg, (b["id"], "rule")
        # "Detach two x ATGM detachments to Commando Platoon" — a sub-unit's line names the
        # receiver itself, and that naming beats the heading it sits under.
        if detached:
            # "Surveillance Platoon. Detach BFSR detachments to companies as ordered" — the
            # heading above this line is where the element comes FROM. If the line names no
            # recipient, the attribute stays empty rather than naming the source as the
            # receiver, which would reverse the relation the table records.
            named = _detach_target(body)
            row["GroupedTo"] = named
            if named:
                prov["GroupedTo"] = (b["id"], "rule")
            else:
                prov.pop("GroupedTo", None)
        B.put("Grouping", row, prov)


_DETACH_TO = re.compile(r"\bdetach(?:ed)?\b.*?\bto\s+(.+?)(?:\s+for\b|\s+as\b|[.,]|$)", re.I)
_DETACH_WHAT = re.compile(r"\bdetach(?:ed)?\s+(.+?)\s+to\b", re.I)


def _detach_element(body: str) -> str:
    m = _DETACH_WHAT.search(body)
    return _clean_element(m.group(1)) if m else ""


def _detach_target(body: str) -> str:
    """The receiving unit a detachment line names, when it names one.

    "Detach BFSR detachments to companies as ordered" names no unit: "companies as ordered" is a
    class of recipients the order has not yet chosen between, so the attribute is left empty
    rather than filled with a word that is not a unit.
    """
    m = _DETACH_TO.search(body)
    if not m:
        return ""
    target = " ".join(m.group(1).split()).strip(" .,")
    named = units_in(target)
    if not named:
        return ""
    name = named[0]
    if not re.search(r"[A-Z]|\d", name.replace(name.split()[-1], "", 1) or name[:-1]):
        return ""            # a bare "companies"/"platoons" with nothing identifying which
    return name


_ASIDE = re.compile(r"\s*\((?:from|to be|ex)\b[^)]*\)"
                    r"|\s*\bfrom\s+(?:medium|divisional|[A-Z])[^.]*"
                    r"|\s*\bfor\s+phase\s*\d+(?:\s+only)?"
                    r"|\s*\bfor\s+(?:the\s+)?entire\s+duration[^.]*", re.I)


def _clean_element(name: str) -> str:
    out = _ASIDE.sub("", name or "").strip(" .,")
    out = re.sub(r"^(?:two|three|four|\d+)\s*(?:x|×)\s*", "", out, flags=re.I)
    out = _LABEL_RE.sub("", out).strip(" .,")
    if norm(out) in ("orders later", "to be discussed", "", "nil", "none"):
        return ""
    return " ".join(out.split())


def _element_rule(body: str) -> str:
    """The attached element, where the model gave nothing usable: the line up to its first
    aside, with a leading quantity and a sub-unit label removed."""
    out = re.split(r"\.\s+Detach\b", body, 1)[0]
    out = _ASIDE.sub("", out).strip(" .,")
    out = re.sub(r"^(?:two|three|four|\d+)\s*(?:x|×)\s*", "", out, flags=re.I)
    return " ".join(out.split())


def _prelim(B: Builder, group: dict, asked: list[dict]) -> None:
    """The preliminary operations the order states, one row each. The sentence joins two with
    'and', which is the one place a paragraph holds more rows than it has clauses a rule can cut
    reliably, so the model splits it and each half is checked back against the sentence."""
    unit = B.rec["MetaData"].get("UnitName") or ""
    for b in group["blocks"]:
        if not _PRELIM_RE.match(b["text"]):
            continue
        rows = [r for r in asked if str(r.get("src") or "").strip() == b["id"]] or asked
        for r in rows:
            op, src = B.verified("PrelimOpsInfo", "PrelimOps", r.get("PrelimOps"), [b["id"]])
            if not op:
                continue
            row = row_template("PrelimOpsInfo")
            prov = {"UnitName": ("p000", "rule"), "PrelimOps": (src, "model"),
                    "Remarks": (b["id"], "rule")}
            row.update({"UnitName": unit, "PrelimOps": op, "Remarks": b["text"],
                        "Task": task_code(op)})
            prov["Task"] = (b["id"], "derived")
            tasked, tsrc = B.verified("PrelimOpsInfo", "TaskedUnit", r.get("TaskedUnit"), [b["id"]])
            if tasked:
                row["TaskedUnit"], prov["TaskedUnit"] = tasked, (tsrc, "model")
            else:
                named = units_in(b["text"])
                if len(named) == 1:
                    row["TaskedUnit"], prov["TaskedUnit"] = named[0], (b["id"], "rule")
            dtg = _dtg_after(b["text"], op)
            if dtg:
                row["DTG"], prov["DTG"] = dtg, (b["id"], "rule")
            B.put("PrelimOpsInfo", row, prov)


def _dtg_after(sentence: str, clause: str) -> str:
    """The time that follows a clause inside a compound sentence: 'establish roadblock at Area
    Flat by 2330 hrs 10 Feb 25 and demolish bridge at Berm by 0030 hrs 11 Feb 25' gives each half
    its own deadline."""
    found = dtg_grammar.after(sentence, clause)
    return found.labelled if found else ""


_SENT_RE = re.compile(r"(?<=[.])\s+(?=[A-Z0-9])")
_PAREN_RE = re.compile(r"\s*\([^)]*\)")
_SO_AS_TO = re.compile(r"\bso\s+as\s+to\s+(\w+)\s+(.+)$", re.I)


def _own_sit_rule(block: dict) -> list[tuple[str, str]]:
    """(formation, task) pairs from a paragraph of own-situation prose.

    One sentence names one formation and what it will do, so the actor is the formation mention
    closest before the sentence's verb and the task is what follows it. A trailing purpose
    clause ("so as to induct 223 Armoured Brigade to a Projection Area") names a second
    formation and its own task, and is read as one.
    """
    out: list[tuple[str, str]] = []
    for sent in _SENT_RE.split(block["text"]):
        m = re.search(r"\b(?:will|is\s+to|are\s+to)\s+", sent, re.I)
        if not m:
            continue
        # The actor is read with brackets removed, so an aside naming another unit cannot be
        # mistaken for the subject; the task is read from the sentence as written.
        before, after = _PAREN_RE.sub("", sent[:m.start()]), sent[m.end():]
        actors = units_in(before)
        if not actors:
            continue
        purpose = _SO_AS_TO.search(after)
        task = after
        if purpose:
            task = after[:purpose.start()].rstrip(" ,.")
            tgt = units_in(purpose.group(2))
            if tgt:
                rest = purpose.group(2).replace(tgt[0], "", 1)
                out.append((tgt[0], " ".join(f"{purpose.group(1)} {rest}".split()).strip(" ,.")))
        out.append((actors[-1], " ".join(task.split()).strip(" ,.")))
    # document order, so a reader of the table reads the paragraph in the order it is written
    return sorted(set(out), key=lambda ab: block["text"].find(ab[0]))


def _own_sit(B: Builder, group: dict, asked: list[dict]) -> None:
    """SITUATION > Own names the formations above and beside this unit and what each is to do.

    Splitting a paragraph of prose into (formation, task) pairs is open-vocabulary work, so the
    model is asked for it and every half is checked back against the paragraph. Where the model
    returns fewer formations than the paragraph names — a 4-billion-parameter model returned one
    pair for a paragraph holding four — the sentence's own grammar supplies the rest.
    """
    unit = B.rec["MetaData"].get("UnitName") or ""
    seen: set[frozenset] = set()

    def add(sub_name: str, task: str, ssrc: str, tsrc: str, how: str) -> None:
        key = frozenset(_toks(sub_name))
        if not key or key in seen:
            return
        seen.add(key)
        row = row_template("OwnSitInfo")
        row.update({"UnitName": unit, "SubUnit": sub_name, "Task": task})
        B.put("OwnSitInfo", row, {"UnitName": ("p000", "rule"), "SubUnit": (ssrc, how),
                                  "Task": (tsrc or ssrc, how)})

    for r in asked:
        src = str(r.get("src") or "").strip()
        ids = [src] if src in group["ids"] else group["ids"]
        name, ssrc = B.verified("OwnSitInfo", "SubUnit", r.get("SubUnit"), ids)
        if not name or not units_in(name):
            continue
        task, tsrc = B.verified("OwnSitInfo", "Task", r.get("Task"), ids, mode="subseq")
        add(name, task, ssrc, tsrc, "model")
    for b in group["blocks"]:
        for name, task in _own_sit_rule(b):
            add(name, task, b["id"], b["id"], "rule")


def _comd_electr(B: Builder, group: dict, asked: list[dict]) -> None:
    """COMMAND AND ELECTRONICS, where the order gives anything. In OO33 it says what the section
    will contain and names no headquarters, so every proposed row fails the span check and the
    table stays empty — which is the right answer, not a failure."""
    for r in asked:
        src = str(r.get("src") or "").strip()
        ids = [src] if src in group["ids"] else group["ids"]
        hq, hsrc = B.verified("ComdElectr", "HQName", r.get("HQName"), ids)
        loc, lsrc = B.verified("ComdElectr", "Loc", r.get("Loc"), ids)
        if not hq:
            continue
        row = row_template("ComdElectr")
        row.update({"HQName": hq, "Loc": loc, "PhNum": str(r.get("PhNum") or "")})
        B.put("ComdElectr", row, {"HQName": (hsrc, "model"), "Loc": (lsrc or hsrc, "model")})


def _heading_id(B: Builder, unit: str) -> str:
    for b in B.blocks.values():
        if b["kind"] in ("subsection", "section") and same_unit(b["text"], unit):
            return b["id"]
    return "p000"


def _unit_data(B: Builder, blocks: list[dict]) -> None:
    """One row per element the battalion is built from: the issuing unit, every sub-unit the
    order gives a heading to, and every sub-unit named inside one of those blocks. Attached
    detachments are not duplicated here — Grouping is where their attachment is the fact."""
    md = B.rec["MetaData"]
    rows: list[tuple[str, str]] = []
    if md.get("UnitName"):
        rows.append((md["UnitName"], "p000"))
    for b in blocks:
        # Every heading under EXECUTION that is not one of the order's own structural headings
        # names an element of the battalion group — including "Artillery", which carries no word
        # like Company or Platoon to recognise it by.
        if (b["kind"] == "subsection" and norm(b["section"]).startswith("execution")
                and not _STRUCTURAL.match(b["text"])):
            rows.append((b["text"], b["id"]))
        elif b["kind"] == "body":
            m = re.match(r"^((?:[A-Z][A-Za-z]*\s+)*(?:Platoon|Pl|Troop|Section|Battery))\s*[.:]", b["text"])
            if m:
                rows.append((" ".join(m.group(1).split()), b["id"]))

    seen: set[frozenset] = set()
    for name, bid in rows:
        key = frozenset(re.findall(r"[a-z0-9]+", norm(name)))
        if not key or key in seen:
            continue
        seen.add(key)
        row = row_template("UnitData")
        row["UnitName"] = name
        prov = {"UnitName": (bid, "heading" if bid != "p000" else "rule")}
        # The unit's own task and phase, taken from the Tasking rows already accepted for it.
        mine = [r for r in B.rec["Tasking"] if same_unit(r.get("UnitName"), name)]
        anchor = next((c.block for c in B.cells
                       if c.table == "Tasking" and c.field == "Remarks"
                       and same_unit(B.rec["Tasking"][c.row].get("UnitName"), name)), bid)
        if mine:
            # The unit's principal task: the one that takes an objective if it has one, else the
            # first the order gives it. Either way it is a task the order states for this unit.
            principal = next((r for r in mine if r.get("Task") == 2), mine[0])
            pi = B.rec["Tasking"].index(principal)
            task = _principal_task(str(principal.get("Remarks") or ""))
            if task:
                row["RelatedTask"] = task
                prov["RelatedTask"] = (B.source_of("Tasking", pi, "Remarks", anchor), "derived")
            if principal.get("Phaseno"):
                row["Phaseno"] = principal["Phaseno"]
                prov["Phaseno"] = (B.source_of("Tasking", pi, "Phaseno", anchor), "derived")
            if principal.get("DTG"):
                row["DTG"] = principal["DTG"]
                prov["DTG"] = (B.source_of("Tasking", pi, "DTG", anchor), "derived")
        elif name == md.get("UnitName") and md.get("Mission"):
            row["RelatedTask"] = _principal_task(md["Mission"])
            row["DTG"] = dtg_of(md["Mission"])[0]
            prov["RelatedTask"] = (_mission_block(B), "derived")
            prov["DTG"] = (_mission_block(B), "rule")
        else:
            # A unit the order never tasks but does group from: its line in someone's grouping
            # says what it contributes, which is the only thing the order says about it.
            g = next((r for r in B.rec["Grouping"]
                      if re.match(rf"^{re.escape(name)}\s*[.:]", str(r.get("Remarks") or ""), re.I)), None)
            if g:
                task = _principal_task(re.sub(rf"^{re.escape(name)}\s*[.:]\s*", "",
                                              str(g["Remarks"]), flags=re.I))
                if task:
                    row["RelatedTask"] = task
                    gi = B.rec["Grouping"].index(g)
                    prov["RelatedTask"] = (next((c.block for c in B.cells if c.table == "Grouping"
                                                 and c.row == gi and c.field == "Remarks"), bid), "derived")
        B.put("UnitData", row, prov)



# A deadline is part of the task's timing, which UnitData records in its own DTG attribute, so
# the task text stops where the timing starts.
_TIME_TAIL = re.compile(r"\s+\b(?:by|nlt|not\s+later\s+than|ebnlt)\b\s+\d{3,4}\s*hrs.*$"
                        r"|\s+\bby\b\s+\d{3,4}\s*hrs.*$", re.I)


def _principal_task(remark: str) -> str:
    """A task as a task, not as a sentence: without its phase label, without the subject that
    states whose task it is (UnitData already has a UnitName), and without the deadline."""
    out = strip_prefix(remark)
    m = re.search(r"\b(?:will|is\s+to|are\s+to)\s+", out, re.I)
    if m and units_in(out[:m.start()]):
        out = out[m.end():]
    return " ".join(_TIME_TAIL.sub("", out).strip(" .,").split())


def _mission_block(B: Builder) -> str:
    return next((c.block for c in B.cells if c.table == "MetaData" and c.field == "Mission"), "p000")


def _area_defining(B: Builder) -> None:
    """Areas this order defines for its own operation, taken from the objectives its own tasking
    rows name. Nothing is read from the formations above: Paris, Ulm and the Projection Area are
    other formations' objectives and belong in OwnSitInfo.

    This is the table the whole-order passes did worst on — 13 rows against 7 gold — because
    nothing stopped them inventing an area. Here an area exists only because a task named it.
    """
    have = {_squash(r.get("Remarks")) for r in B.rec["AreaDefining"]}
    # Several tasks can name one area: D Company is to capture Kigali West in Phase 2 and B
    # Company is to be prepared to capture it if it turns out to be weakly held. The area is
    # defined by the task that is actually scheduled — the one carrying a time — so candidates
    # are gathered first and the scheduled one wins. Taking whichever came first gave the
    # contingency's phase and no deadline.
    candidates: dict[str, tuple[int, dict]] = {}
    for i, r in enumerate(B.rec["Tasking"]):
        name = _area_subject(str(r.get("Objective") or ""))
        if not name or not _defines_area(r):
            continue
        key = _squash(_area_name(name))
        if not key or key in have:
            continue
        prev = candidates.get(key)
        if prev is None or (not prev[1].get("DTG") and r.get("DTG")):
            candidates[key] = (i, r)

    for key, (i, r) in candidates.items():
        name = _area_subject(str(r.get("Objective") or ""))
        anchor = next((c.block for c in B.cells
                       if c.table == "Tasking" and c.row == i and c.field in ("Objective", "Remarks")), "")
        row = row_template("AreaDefining")
        row.update({"AreaType": _area_type(name), "Phaseno": r.get("Phaseno"),
                    "RelatedTask": _area_task(str(r.get("Remarks") or ""), name),
                    "DTG": r.get("DTG") or "", "Remarks": _area_name(name)})
        B.put("AreaDefining", row, {
            "*": (anchor, "derived"),
            "Remarks": (B.source_of("Tasking", i, "Objective", anchor), "derived"),
            "Phaseno": (B.source_of("Tasking", i, "Phaseno", anchor), "derived"),
            "DTG": (B.source_of("Tasking", i, "DTG", anchor), "derived"),
        })


# An area is defined by the task that takes, builds or destroys it. A unit supporting someone
# else's attack, held in reserve for it, or inducting the unit that makes it refers to an area
# the order has already defined elsewhere, and must not define it a second time.
_AREA_ACTIONS = {2, "establish", "demolish", "infiltrate", "occupy", "clear", "prepare", "seize"}
_NOT_AN_AREA = re.compile(r"\benem(?:y|ies)\b|\bcounter\s?attack\b|\bforce\b", re.I)
_LEAD_VERB = re.compile(
    r"^(?:be\s+prepared\s+to\s+)?(?:capture|seize|secure|establish|demolish|clear|occupy"
    r"|provide|act|induct|infiltrate|engage|prepare(?:\s+and\s+\w+)?)\s+", re.I)


def _defines_area(row: dict) -> bool:
    task = row.get("Task")
    if isinstance(task, str):
        task = task.lower()
    return task in _AREA_ACTIONS


def _area_subject(objective: str) -> str:
    """The place inside an objective. The model sometimes returns the whole task phrase; the
    leading verb is removed, and an enemy force is not a place at all."""
    out = _LEAD_VERB.sub("", " ".join(objective.split())).strip(" .,")
    if not out or _NOT_AN_AREA.search(out) or len(out.split()) > 8:
        return ""
    return out


_AREA_WORDS = [("rendezvous", "RV"), (" rv", "RV"), ("bridge", "Bridge"), ("roadblock", "Area"),
               ("area", "Area"), ("firm base", "FB"), ("fup", "FUP"), ("forming up", "FUP")]


def _area_task(remark: str, name: str) -> str:
    """The action the area is defined by: 'establish roadblock' rather than bare 'establish',
    where the order words the task that way."""
    action = task_name(remark)
    head = _area_name(name)
    if head and head != name:
        qualifier = name[:name.lower().rfind(head.lower())].strip(" .,")
        qualifier = re.sub(r"\b(?:at|on|near)\b\s*$", "", qualifier, flags=re.I).strip()
        if qualifier and not isinstance(task_code(remark), int):
            return f"{action} {qualifier}".strip()
    return action


def _area_type(name: str) -> str:
    n = norm(name)
    for word, kind in _AREA_WORDS:
        if word in n:
            return kind
    return "Objective"


def _area_name(name: str) -> str:
    """'roadblock at Flats' is a task at an area called Flats; the area's name is what follows
    the preposition. 'bridge at Berm' names the bridge's location the same way."""
    m = re.search(r"\b(?:at|on|near)\s+(.+)$", name, re.I)
    return " ".join((m.group(1) if m else name).split()).strip(" .,")


# ── the run ───────────────────────────────────────────────────

def run(source: str, doc_id: str = "opord_doc") -> tuple[dict, dict]:
    """Returns (record, mapping). The record is exactly the ten tables and nothing else, so it
    validates and scores like any other; the mapping is where each of its cells came from."""
    t0 = time.time()
    blocks = segment(source)
    gs = group_blocks(blocks)
    B = Builder(blocks)
    logger.info("=" * 62)
    logger.info("GROUNDED START — %s: %d paragraphs, %d groups", doc_id, len(blocks), len(gs))

    _front_matter(B, blocks)

    plan: list[tuple[dict, list[str]]] = [(g, route(g)) for g in gs]
    answers: dict[tuple[str, str], list[dict]] = {}
    for g, want in plan:
        for table in want:
            if table in ASK:
                answers[(g["path"], table)] = _ask(g, table)

    enemy = [b for g, _ in plan if norm(g["subsection"]).startswith("enemy") for b in g["blocks"]]
    own = [b for g, _ in plan if norm(g["subsection"]).startswith("own") for b in g["blocks"]]

    for g, want in plan:
        if "MetaData" in want and norm(g["section"]).startswith("mission"):
            _mission(B, g)
    _situation(B, enemy, own)
    for g, want in plan:
        if "PhaseInfo" in want:
            _general(B, g)
    # The General block can task a unit directly ("C Company will act as reserve to all phases"),
    # and it comes first in the order, so it comes first in the table.
    for g, want in plan:
        if "Tasking" in want and norm(g["subsection"]).startswith("general"):
            _general_tasking(B, g)
    for g, want in plan:
        # Dispatch on where the routing sent the group, not on the order's label for it. OO33
        # labels a unit's tasks "Tasks."; the five-paragraph format puts them under the unit's
        # own heading with no label at all, and keying on the label meant those groups were
        # routed to Tasking and then never read.
        if "Tasking" in want and not norm(g["subsection"]).startswith(
                ("general", "concept", "coordinat", "co-ordinat")):
            _tasking(B, g, answers.get((g["path"], "Tasking"), []))
    for g, want in plan:
        if norm(g["subsection"]).startswith(("coordinat", "co-ordinat")):
            _coordinating_timings(B, g)
    for g, want in plan:
        if "Grouping" in want:
            _grouping(B, g, answers.get((g["path"], "Grouping"), []))
        if "PrelimOpsInfo" in want:
            _prelim(B, g, answers.get((g["path"], "PrelimOpsInfo"), []))
        if "OwnSitInfo" in want:
            _own_sit(B, g, answers.get((g["path"], "OwnSitInfo"), []))
        if "ComdElectr" in want:
            _comd_electr(B, g, answers.get((g["path"], "ComdElectr"), []))

    _area_defining(B)
    _unit_data(B, blocks)

    if not str(B.rec["MetaData"].get("OpOrdInfo") or "").strip():
        B.rec["MetaData"]["OpOrdInfo"] = doc_id

    ok, errors, warnings = validate(B.rec)
    mapping = _mapping(B, blocks, plan, time.time() - t0)
    logger.info("GROUNDED COMPLETE — valid=%s, errors=%d, warnings=%d, %d cells, %.1fs",
                ok, len(errors), len(warnings), len(B.cells), time.time() - t0)
    logger.info("=" * 62)
    return B.rec, mapping


_PHASE_TIME = re.compile(r"\bphase\s*[-–]?\s*(\d+)", re.I)


def _coordinating_timings(B: Builder, group: dict) -> None:
    """Times stated in Coordinating Instructions, applied to the rows they belong to.

    A line is matched to rows by what it names: a unit, a phase, or both. A line that names
    neither — "Rules of engagement: minimize collateral damage" — carries no timing and is left
    alone, as is any row that already has a time from its own task line.
    """
    for b in group["blocks"]:
        text = b["text"]
        if DEFERRED.search(text):
            continue
        when, timing = dtg_of(text)
        if not when:
            continue
        units = units_in(text)
        phase = _PHASE_TIME.search(text)
        phase_no = int(phase.group(1)) if phase else None
        if not units and phase_no is None:
            continue
        for i, row in enumerate(B.rec["Tasking"]):
            if row.get("DTG"):
                continue
            if units and not any(same_unit(row.get("UnitName"), u) for u in units):
                continue
            if phase_no is not None and row.get("Phaseno") not in (None, "", phase_no):
                continue
            row["DTG"] = when
            B._accept("Tasking", i, "DTG", when, b["id"], "rule")
            if not row.get("TimingType") and timing:
                row["TimingType"] = timing
                B._accept("Tasking", i, "TimingType", timing, b["id"], "derived")


def _general_tasking(B: Builder, group: dict) -> None:
    """A line in EXECUTION > General that names a unit and gives it a task for the whole
    operation, rather than describing a phase."""
    for b in group["blocks"]:
        text = b["text"]
        if (phase_of(text) is not None or _PRELIM_RE.match(text)
                or re.search(r"\bphases?\b:", text) or DEFERRED.search(text)):
            continue
        units = units_in(text)
        if not units or not re.search(r"\bwill\b|\bis to\b", text, re.I):
            continue
        unit = units[0]
        if same_unit(unit, B.rec["MetaData"].get("UnitName") or ""):
            continue
        row = row_template("Tasking")
        row.update({"UnitName": unit, "Task": task_code(re.sub(r"^.*?\bwill\b", "", text, flags=re.I)),
                    "Remarks": text})
        B.put("Tasking", row, {"UnitName": (b["id"], "rule"), "Task": (b["id"], "derived"),
                               "Remarks": (b["id"], "rule")})


UNMAPPED_WHY = [
    (re.compile(r"^(this section will contain|details of)\b", re.I),
     "Section preamble: names what the section will contain, states no value."),
    (re.compile(r"\bwill be discussed separately\b|\bto be discussed\b|\borders later\b", re.I),
     "Deferred by the order itself."),
    (re.compile(r"^as in sketch\b|\bsketch\b", re.I),
     "Given by reference to a sketch; the ten tables have no terrain attribute."),
    (re.compile(r"^others?\s*…?$|^tasking$", re.I), "Placeholder."),
    (re.compile(r"\btendency to ignore\b", re.I), "Commentary on how orders are written."),
]


def is_structural(block: dict) -> bool:
    """A block that names a part of the order rather than stating anything.

    Headings, and the bare labels the order puts above a unit's grouping or tasks. A label that
    carries its content in the same paragraph ("Grouping. Orders later.") is not structural: the
    text after the label is data.
    """
    if block["kind"] in ("section", "subsection"):
        return True
    return block["kind"] == "label" and len(block["text"].split()) <= 2


def _why_unmapped(block: dict, routed: bool) -> str:
    if is_structural(block):
        return "Heading: scopes the paragraphs under it."
    for rx, why in UNMAPPED_WHY:
        if rx.search(block["text"]):
            return why
    if not routed:
        sec = block["section"] or "this section"
        return f"{sec.title()} has no attribute in the ten tables."
    return "Routed to a table, but nothing in the paragraph survived the span check."


def _mapping(B: Builder, blocks: list[dict], plan: list, elapsed: float) -> dict:
    cells = [c.as_dict() for c in B.cells]
    by_block: dict[str, list[dict]] = {}
    for c in cells:
        by_block.setdefault(c["block"], []).append(c)
    routed_paths = {g["path"]: want for g, want in plan}

    out_blocks = []
    for b in blocks:
        mine = by_block.get(b["id"], [])
        want = routed_paths.get(b["path"], [])
        out_blocks.append({
            **{k: b[k] for k in ("id", "idx", "text", "kind", "section", "subsection", "label", "path")},
            "routed_to": want,
            "cells": [{"table": c["table"], "row": c["row"], "field": c["field"],
                       "value": c["value"], "how": c["how"]} for c in mine],
            "status": "mapped" if mine else ("heading" if is_structural(b) else "unmapped"),
            "why": "" if mine else _why_unmapped(b, bool(want)),
        })
    # What "mapped" is counted out of: paragraphs that could state something, which excludes
    # headings and the order's bare labels.
    body = [b for b in out_blocks if b["status"] != "heading" or b["cells"]]
    how = {}
    for c in cells:
        how[c["how"]] = how.get(c["how"], 0) + 1
    return {
        "doc_id": B.rec["MetaData"].get("OpOrdInfo") or "",
        "blocks": out_blocks,
        "cells": cells,
        "rejected": B.rejected,
        "summary": {
            "paragraphs": len(blocks),
            "body_paragraphs": len(body),
            "mapped": sum(1 for b in body if b["cells"]),
            "unmapped": sum(1 for b in body if not b["cells"]),
            "cells": len(cells),
            "by_origin": how,
            "rejected": len(B.rejected),
            "elapsed_s": round(elapsed, 1),
        },
    }
