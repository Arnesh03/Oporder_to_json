"""One model call per table of the DB-from-Op-Order schema.

The v1 pipeline split an order into three passes that matched its nested sections. The v2
specification is ten flat tables instead, so the natural unit of work is the table: each pass
is given the whole order and asked for exactly one table's rows, with that table's attributes,
their declared types and the codes the specification lists for them.

Two properties carry over from the v1 design and are the reason this is not simply ten
prompts in a loop:

  * the record starts as a complete template, so a pass that returns nothing leaves an empty
    table rather than a missing one;
  * every pass is told that a value it cannot find in the order must be left empty. The
    specification is a database definition, not an invitation to infer.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

from .logger import get_logger
from .llm_client import _chat
from .schema_v2 import lexicon, row_template, tables, template, validate

logger = get_logger("table_agents")


def _call(prompt: str) -> str:
    """One table pass.

    No JSON schema is attached to the request: each pass asks for one table, so constraining
    the reply to the whole-record schema would constrain it to the wrong shape. The reply is
    parsed and then coerced to the table's declared attributes instead.
    """
    return _chat([{"role": "user", "content": prompt}])

SYSTEM = (
    "You convert a military Operation Order into rows of a database table.\n"
    "You are given the full order and the definition of ONE table.\n"
    "Return JSON only. No commentary, no markdown fence.\n"
    "Every value you emit must appear in the order text. If the order does not state a value, "
    "leave it empty (\"\" for text, null for a number). Never infer a value from how orders "
    "are usually written.\n"
    "An empty field is a correct answer. A plausible value the order does not contain is a "
    "wrong answer, and is worse than leaving the field empty.\n"
    "Copy values as the order writes them. Do not paste whole paragraphs into a field that "
    "asks for a name, a number or a reference."
)

# Per-attribute guidance, added where a live run showed the model misreading the intent of a
# field. OpOrdInfo came back holding the entire order body; Formation came back populated on an
# order that never mentions a formation.
FIELD_HINT = {
    ("Tasking", "Task"): ("the code whose meaning matches this row's action; if the action is not "
                          "one of the listed codes, write the action itself as text "
                          "(e.g. \"capture\", \"infiltrate\") rather than guessing a code"),
    ("PhaseInfo", "Task"): "the action of that phase, as a listed code or as text",
    ("PrelimOpsInfo", "Task"): "the action, as a listed code or as text",
    ("Tasking", "Objective"): "what this row's unit is to achieve, as the order words it; never leave it blank if the order states one",
    ("Grouping", "UnitName"): "the element being grouped or attached (e.g. an ATGM detachment, an artillery FOO)",
    ("Grouping", "GroupedTo"): "the unit that RECEIVES it (e.g. the company the FOO is attached to) \u2014 not the other way round",
    ("Grouping", "GroupedUnit"): "the identifier of the element named in UnitName",
    ("MetaData", "OpOrdInfo"): "a short reference or operation name only, never the order body",
    ("MetaData", "OpOrdNumber"): "the numeric order number only; leave null if the order gives no number",
    ("MetaData", "Mission"): "the mission statement sentence, not the whole order",
    ("Tasking", "Formation"): "only if the order names a formation such as '1 front'; otherwise null",
    ("Tasking", "StartLoc"): "only a grid reference or named start point stated in the order",
    ("Grouping", "Qty"): "only if the order states a quantity; otherwise null",
}

# Tables whose rows are keyed on a unit; naming the key helps the model emit one row per unit
# instead of one row for the whole order.
ROW_HINT = {
    "PrelimOpsInfo": "one row per preliminary operation stated in the order",
    "PhaseInfo":     "one row per phase of the operation",
    "Tasking":       "one row per task given to a unit, per phase",
    "Grouping":      ("one row per grouping or attachment stated in the order. UnitName is the element "
                      "being attached; GroupedTo is the unit receiving it"),
    "AreaDefining":  "one row per named area, objective, boundary or phase line",
    "UnitData":      ("one row for EVERY unit named anywhere in the order \u2014 the issuing unit AND "
                      "each subordinate company, platoon, detachment and attached element. An order "
                      "naming six units produces six rows, not one summary row"),
    "SitInfo":       "a single row describing the enemy and own situation",
    "OwnSitInfo":    "one row per subordinate unit whose own situation is given",
    "ComdElectr":    "one row per headquarters or command post named in the order",
}


def _codes_for(table: str) -> str:
    """The specification's coded values for whichever fields this table uses."""
    lex = lexicon()
    types = lex["field_types"][table]
    out = []
    for field in types:
        spec = lex.get(field)
        if not isinstance(spec, dict):
            continue
        if "codes" in spec:
            pairs = ", ".join(f"{v} = {k}" for k, v in spec["codes"].items())
            tail = ("; anything else: write it as text, do not force one of these codes"
                    if spec.get("open") else "")
            out.append(f"  {field}: {pairs}{tail}")
        elif "values" in spec:
            out.append(f"  {field}: one of {', '.join(spec['values'])}")
    return "\n".join(out)


def build_prompt(table: str, order_text: str) -> str:
    lex = lexicon()
    types = lex["field_types"][table]
    is_object = lex["table_cardinality"][table] == "object"
    attrs = "\n".join(
        f"  {f}: {t}" + (f"   ({FIELD_HINT[(table, f)]})" if (table, f) in FIELD_HINT else "")
        for f, t in types.items())
    codes = _codes_for(table)
    shape = ("a single JSON object with exactly these attributes"
             if is_object else
             'a JSON array of row objects, each with exactly these attributes')
    hint = ROW_HINT.get(table)
    return (
        f"{SYSTEM}\n\n"
        f"TABLE: {table}\n"
        f"ATTRIBUTES (name: type)\n{attrs}\n"
        + (f"\nCODED VALUES\n{codes}\n" if codes else "")
        + (f"\nROWS: {hint}\n" if hint else "")
        + "\nRULES\n"
          "  Emit one row per thing the order actually states. Do not summarise several into one,\n"
          "  and do not manufacture rows for combinations the order does not mention.\n"
          "  Where an attribute is coded and the row's value is one of the codes, use that code.\n"
          "  Where it is not, write the value as text. Never pick a code that does not match.\n"
        + f"\nReturn {shape}.\n"
          f'Return it under the key "{table}".\n\n'
          f"ORDER TEXT\n{order_text}\n"
    )


def _parse(raw: str, table: str) -> Any:
    """Pull the table out of whatever the model wrapped it in."""
    txt = raw.strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    try:
        obj = json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"[\[{].*[\]}]", txt, re.S)
        if not m:
            raise
        obj = json.loads(m.group(0))
    if isinstance(obj, dict) and table in obj:
        obj = obj[table]
    return obj


def _coerce(table: str, value: Any) -> Any:
    """Force the model's answer into the table's declared cardinality and attribute set."""
    lex = lexicon()
    is_object = lex["table_cardinality"][table] == "object"
    allowed = list(lex["field_types"][table])

    def one(row: Any) -> dict:
        base = row_template(table)
        if not isinstance(row, dict):
            return base
        for k, v in row.items():
            if k in allowed:
                base[k] = v
        return base

    if is_object:
        return one(value if isinstance(value, dict) else {})
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    return [one(r) for r in value if isinstance(r, dict)]


def extract_table(table: str, order_text: str) -> Any:
    t0 = time.time()
    raw = _call(build_prompt(table, order_text))
    try:
        parsed = _parse(raw, table)
    except Exception as exc:                       # noqa: BLE001
        logger.warning("%s: unparsable reply (%s); leaving the table empty", table, exc)
        parsed = {} if lexicon()["table_cardinality"][table] == "object" else []
    value = _coerce(table, parsed)
    n = 1 if isinstance(value, dict) else len(value)
    logger.info("%-14s %5.1fs  %d row(s)", table, time.time() - t0, n)
    return value


# A 4-billion-parameter model does not reliably classify a coded field: across three runs of
# OO33 it assigned a near-constant Task code regardless of the row, first 1 and then 2. The row
# text it produces is correct, though, so the code is derived from that text deterministically
# rather than asked for again. This is the same stance the project takes elsewhere: where a
# decision can be computed, compute it instead of prompting for it.
_TASK_FROM_TEXT = [
    ("provide firebase", 3), ("firebase", 3), ("fire base", 3), ("support by fire", 3),
    ("act as reserve", 1), ("in reserve", 1), ("as reserve", 1), ("be prepared to reinforce", 1),
    ("capture", 2), ("seize", 2), ("clear and secure", 2), ("secure", 2), ("attack", 2),
]


def _recode_task(rec: dict) -> int:
    """Set Task from the row's own words where those words name a listed action.

    A row whose action is not in the specification's list keeps whatever the pass produced, so
    nothing is destroyed: the lexicon marks Task open and the validator warns rather than fails.
    """
    changed = 0
    for table, text_fields in (("Tasking", ("Objective", "Remarks")),
                               ("PhaseInfo", ("Task",)),
                               ("PrelimOpsInfo", ("PrelimOps", "Remarks"))):
        for row in rec.get(table) or []:
            if not isinstance(row, dict):
                continue
            blob = " ".join(str(row.get(f) or "") for f in text_fields).lower()
            if not blob.strip():
                continue
            # Match on what the row's action STARTS with, not on any word anywhere in it.
            # "Induct D Company for attack on Kigali West" is an induct, not an attack, and
            # matching "attack" in passing coded it as a capture.
            head = " ".join(str(row.get(text_fields[0]) or "").lower().split())
            hit = next((c for phrase, c in _TASK_FROM_TEXT if head.startswith(phrase)), None)
            if hit is None and not head:
                hit = next((c for phrase, c in _TASK_FROM_TEXT if blob.strip().startswith(phrase)), None)
            if hit is not None:
                if row.get("Task") != hit:
                    logger.info("%s: Task %r -> %d (listed action)", table, row.get("Task"), hit)
                    row["Task"] = hit
                    changed += 1
                continue
            # No listed action. A numeric code here asserts something the specification does
            # not support, so the action is written as text instead — which the lexicon permits
            # (Task is an open set) and the validator reports as a warning rather than an error.
            if isinstance(row.get("Task"), int):
                verb = _leading_verb(blob)
                if verb:
                    logger.info("%s: Task %r -> %r (action not in the code list)",
                                table, row.get("Task"), verb)
                    row["Task"] = verb
                    changed += 1
    return changed


_VERB_STOP = {"the", "a", "an", "to", "be", "will", "is", "are", "and", "not", "no"}


def _leading_verb(blob: str) -> str:
    """The first meaningful word of a row's own text, used when no listed code applies."""
    for tok in blob.split():
        tok = "".join(c for c in tok if c.isalpha()).lower()
        if tok and tok not in _VERB_STOP:
            return tok
    return ""


def run_table_agents(text: str, doc_id: str = "opord_doc") -> dict:
    """Ten passes, one per table, merged onto the complete template."""
    t0 = time.time()
    logger.info("=" * 60)
    logger.info("TABLE-AGENT START — doc_id=%s, %d chars", doc_id, len(text))
    out = template()
    out["schema_version"] = "opord_db_v2"
    for table in tables():
        out[table] = extract_table(table, text)
    if isinstance(out.get("MetaData"), dict) and not str(out["MetaData"].get("OpOrdInfo") or "").strip():
        out["MetaData"]["OpOrdInfo"] = doc_id
    recoded = _recode_task(out)
    if recoded:
        logger.info("Task codes derived from row text: %d", recoded)
    ok, errors, warnings = validate(out)
    logger.info("TABLE-AGENT COMPLETE — valid=%s, errors=%d, warnings=%d, elapsed=%.1fs",
                ok, len(errors), len(warnings), time.time() - t0)
    for e in errors[:10]:
        logger.warning("  %s", e)
    logger.info("=" * 60)
    return out
