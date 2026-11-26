"""
Stage 5 — Constrained generation.

For each OODB table (oodb_schema_v2.0.json — table/field names verbatim from
the doctrine reference, Json_1_OODB.pdf), calls a local Ollama model over the
source text routed to that table by pipeline/segment.py + pipeline/entity_pass.py.
Every table except MetaData is an array of row objects (one row per
unit/phase/HQ entry), so the model is asked to return a JSON array (or a
single object for MetaData).

Model choice is a runtime parameter (`--model` / GENERATE_MODEL env var), not
hard-coded, per IMPLEMENTATION_PLAN.md's "select via the eval harness, not by
name" instruction.

Evidence spans are not trusted from model self-report. Instead, after the
model proposes a value, `evidence_check` deterministically verifies each leaf
value against the concatenated source-node text (near-exact span match) or
against a known deterministic transform (DTG reformatting / unit alias
resolution, both of which legitimately change the surface form), and only
those two paths count as traceable. Anything else is left unresolved for
validity_gates.py gate 2 to flag — never silently trusted or deleted.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .entity_pass import AnnotatedNode
from .normalize import Normalizer

REPO_ROOT = Path(__file__).resolve().parent.parent.parent if (Path(__file__).resolve().parent.parent.parent / "schema").exists() else Path(__file__).resolve().parent.parent
SCHEMA_PATH = REPO_ROOT / "schema" / "oodb_schema_v2.0.json"
EXEMPLAR_DIR = REPO_ROOT / "stores" / "exemplar_store"

DEFAULT_MODEL = os.environ.get("GENERATE_MODEL", "qwen2.5:7b")


def _ollama():
    """
    The ``ollama`` package, imported on first use rather than at module scope.

    ``LLM_Parsing/__init__.py`` reaches this module eagerly through
    ``oodb_pipeline/__init__.py``, so a module-level ``import ollama`` made the
    package unimportable wherever ollama was absent - including the multi-agent
    unit pipeline, which never calls a model through it.  That lane talks to the
    same server over plain urllib in ``LLM_Parsing/llm_client.py``.

    Only the two ``chat`` calls in this module need it, so the cost of a missing
    package is paid here, where it is actionable, instead of at import time.
    """
    try:
        import ollama
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on the host
        raise ModuleNotFoundError(
            "The OODB generation lane needs the 'ollama' Python package: "
            "pip install ollama. Nothing else in LLM_Parsing does - the "
            "multi-agent unit pipeline reaches the same Ollama server over "
            "HTTP in LLM_Parsing/llm_client.py."
        ) from exc
    return ollama

# Table names verbatim from oodb_schema_v2.0.json / Json_1_OODB.pdf.
TABLE_NAMES = [
    "MetaData", "PrelimOpsInfo", "Phase Info", "Tasking",
    "Grouping", "Area Defining", "UnitData", "SitInfo", "OwnSitInfo", "Comd&Electr",
]

# oodb_schema_v2.0.json's $defs key for each table's row shape.
ROW_DEF_FOR_TABLE = {
    "MetaData": "MetaData",
    "PrelimOpsInfo": "PrelimOpsInfoRow",
    "Phase Info": "PhaseInfoRow",
    "Tasking": "TaskingRow",
    "Grouping": "GroupingRow",
    "Area Defining": "AreaDefiningRow",
    "UnitData": "UnitDataRow",
    "SitInfo": "SitInfoRow",
    "OwnSitInfo": "OwnSitInfoRow",
    "Comd&Electr": "ComdElectrRow",
}

SYSTEM_PROMPT = (
    "You are extracting information from a military Operation Order (Opord) into a fixed JSON schema. "
    "Rules:\n"
    "1. Only use information present in the SOURCE TEXT below. Never invent, infer beyond what is stated, "
    "or fill in 'typical' values.\n"
    "2. Every table except MetaData is a JSON ARRAY of row objects — one row per distinct unit/phase/area "
    "mentioned. Return [] if the source text has nothing for this table.\n"
    "3. If a field is not mentioned in the source, set it to null rather than guessing.\n"
    "4. For DTG (date-time group) fields, output only the raw date-time value as it literally appears "
    "(e.g. '210800ZSEP26'), without qualifier words like NLT/NET/BY.\n"
    "5. Some fields are integer codes, not free text — a codebook of the codes actually confirmed by "
    "doctrine is given below the source text when relevant. If the concept is present in the source but "
    "the code isn't in that codebook, leave the field null rather than guessing a number.\n"
    "6. Keep free-text fields close to the source wording; do not paraphrase creatively.\n"
    "7. Output must conform exactly to the JSON schema provided."
)

# Only the fields with at least one doctrine-confirmed code get a hint — the
# rest (Own/En, TimingType) have zero confirmed codes (see schema/codebooks/
# own_en_codes.json, timing_type_codes.json) and the model is told nothing
# rather than being handed an empty/misleading codebook.
_CODEBOOK_HINT_FILES = {
    "Task": "task_codes.json",
    "RelatedToPuropse": "related_to_purpose_codes.json",
    "Duration": "duration_codes.json",
}


def _codebook_hint_for_table(table_name: str) -> str | None:
    row_def = ROW_DEF_FOR_TABLE[table_name]
    full_schema = json.loads(SCHEMA_PATH.read_text())
    defs = full_schema["$defs"]
    props = full_schema["$defs"][row_def].get("properties", {})
    lines = []
    for field_name, codebook_file in _CODEBOOK_HINT_FILES.items():
        if field_name not in props:
            continue
        # OwnSitInfo.Task is doctrine-typed String, unlike every other "Task"
        # field (Int) — resolve the property's actual type (following $ref)
        # so the int-code hint is never shown for a field that isn't an int.
        resolved = _inline_refs(props[field_name], defs, (row_def,))
        prop_type = resolved.get("type", [])
        prop_type = [prop_type] if isinstance(prop_type, str) else prop_type
        if "integer" not in prop_type:
            continue
        codebook = json.loads((REPO_ROOT / "schema" / "codebooks" / codebook_file).read_text())
        known = codebook.get("known_codes", {})
        if known:
            pairs = ", ".join(f"{v}={k}" for k, v in known.items())
            lines.append(f"{field_name} codes: {pairs} (leave null if the value doesn't match one of these)")
    return "Known codes for this table:\n" + "\n".join(lines) if lines else None


def _inline_refs(node: Any, defs: dict, _seen: tuple = ()) -> Any:
    """Recursively replaces every {"$ref": "#/$defs/X"} with a deep copy of defs[X].

    Ollama's (llama.cpp) JSON-schema-to-grammar compiler was observed to be
    dramatically slower (or effectively hang, non-deterministically — see
    STRICT_SCHEMA_DECODING below) on schemas with $ref-nested $defs, so this
    fully inlines before anything reaches `format=`. _seen guards against a
    cycle turning into infinite recursion (none of this schema's $defs are
    self-referential today).
    """
    if isinstance(node, dict):
        if "$ref" in node and node["$ref"].startswith("#/$defs/"):
            def_name = node["$ref"].split("/")[-1]
            if def_name in _seen:
                return {"type": ["string", "null"]}  # cycle guard fallback, unused today
            rest = {k: v for k, v in node.items() if k != "$ref"}
            resolved = _inline_refs(defs[def_name], defs, _seen + (def_name,))
            if isinstance(resolved, dict):
                return {**resolved, **rest}
            return resolved
        return {k: _inline_refs(v, defs, _seen) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(item, defs, _seen) for item in node]
    return node


def _schema_for_table(table_name: str) -> dict:
    """Returns the table-level schema: the row schema itself for MetaData
    (a single object), or {"type":"array","items":<row schema>} for every
    other table (all arrays of rows in oodb_schema_v2.0.json)."""
    full_schema = json.loads(SCHEMA_PATH.read_text())
    defs = full_schema["$defs"]
    row_def = ROW_DEF_FOR_TABLE[table_name]
    row_schema = _inline_refs(defs[row_def], defs, (row_def,))
    if table_name == "MetaData":
        return row_schema
    return {"type": "array", "items": row_schema}


# See generate.py's git history / README for the fuller writeup: full
# JSON-schema-locked decoding (format=<schema>) against this Ollama build
# (0.30.6) was measured non-deterministically hanging on some table shapes —
# the same request taking ~2s on one run and >30s on an identical rerun.
# Default strategy is therefore loose JSON mode plus an in-prompt shape
# skeleton, leaning on gate 1 (schema conformance) + the retry-once loop
# instead of the decoder to enforce shape. GENERATE_STRICT_SCHEMA=1 opts back
# into grammar-locked decoding per-call, with a hard timeout and automatic
# fallback, for use against a serving backend that doesn't exhibit this.
STRICT_SCHEMA_DECODING = os.environ.get("GENERATE_STRICT_SCHEMA", "0") == "1"
SCHEMA_CALL_TIMEOUT_SECONDS = float(os.environ.get("GENERATE_SCHEMA_TIMEOUT", "15"))


def _skeleton_for_table(table_name: str) -> Any:
    schema = _schema_for_table(table_name)

    def build(node: dict):
        if node.get("type") == "object" or "properties" in node:
            return {k: build(v) for k, v in node.get("properties", {}).items()}
        if node.get("type") == "array":
            items = node.get("items", {})
            return [build(items)] if (items.get("type") == "object" or "properties" in items) else []
        return None

    return build(schema)


def _slugify_table(table_name: str) -> str:
    """Filesystem-safe stand-in for a table name that contains spaces/'&'
    ("Phase Info" -> "Phase_Info", "Comd&Electr" -> "Comd_Electr"), used only
    for exemplar filenames — the "table" field inside each exemplar file
    still holds the exact schema table name."""
    return table_name.replace(" ", "_").replace("&", "_")


def _load_exemplars(table_name: str, trigger: str | None) -> list[dict]:
    exemplars = []
    for f in EXEMPLAR_DIR.glob(f"{_slugify_table(table_name)}__*.json"):
        data = json.loads(f.read_text())
        exemplars.append(data)
    if trigger:
        exact = [e for e in exemplars if e.get("trigger") == trigger]
        if exact:
            return exact[:2]
    return exemplars[:2]


def _build_messages(table_name: str, source_text: str, trigger: str | None) -> list[dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for ex in _load_exemplars(table_name, trigger):
        messages.append({"role": "user", "content": f"SOURCE TEXT:\n{ex['sourceText']}"})
        messages.append({"role": "assistant", "content": json.dumps(ex["extracted"])})
    hint = _codebook_hint_for_table(table_name)
    user_content = f"SOURCE TEXT:\n{source_text}" + (f"\n\n{hint}" if hint else "")
    messages.append({"role": "user", "content": user_content})
    return messages


def _concat_source(nodes: list[AnnotatedNode]) -> str:
    return "\n".join(f"[{a.node.node_id}] {a.node.text}" for a in nodes)


def _json_mode_messages(table_name: str, base_messages: list[dict]) -> list[dict]:
    skeleton = json.dumps(_skeleton_for_table(table_name))
    return base_messages + [
        {
            "role": "user",
            "content": (
                f"Output valid JSON matching exactly this shape (same keys, fill in real values, "
                f"keep null where the source doesn't say):\n{skeleton}"
            ),
        }
    ]


def _chat_with_timeout(model: str, messages: list[dict], format_arg, timeout: float):
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_ollama().chat, model=model, messages=messages, format=format_arg, options={"temperature": 0})
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            return None


def _empty_value(table_name: str):
    return {} if table_name == "MetaData" else []


def _row_property_names(table_name: str) -> set[str]:
    full_schema = json.loads(SCHEMA_PATH.read_text())
    return set(full_schema["$defs"][ROW_DEF_FOR_TABLE[table_name]].get("properties", {}).keys())


def _normkey(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _canonicalize_row_keys(table_name: str, row: dict) -> dict:
    """The model reliably tries to 'clean up' field names that have spaces or
    slashes ('Location/Polygon' -> 'LocationPolygon', 'Phaseno' -> 'PhaseNo')
    even when the in-prompt skeleton shows the exact key. Rather than treat
    every such near-miss as an unrecoverable schema violation, remap any key
    whose alphanumeric-only lowercase form matches a real row property's —
    genuinely unrecognized keys (e.g. an invented 'DTGStart') are left alone
    for gate 1 to flag rather than guessed at."""
    if not isinstance(row, dict):
        return row

    norm_to_canonical = {_normkey(p): p for p in _row_property_names(table_name)}
    return {norm_to_canonical.get(_normkey(k), k): v for k, v in row.items()}


def _unwrap_self_named_key(table_name: str, parsed: dict) -> dict:
    """The model sometimes nests the real object under a key matching the
    table's own name — e.g. MetaData comes back as
    {"MetaData": {"UnitName": "11 Infantry Division"}, "UnitName": null, ...}
    instead of the flat object directly. Merges such a nested dict into the
    parent (nested values win — that's usually where the model actually put
    its answer) and drops the wrapper key, rather than leaving a spurious
    extra property for gate 1 to reject and the real value stranded inside it."""
    wrapper_key = next((k for k, v in parsed.items() if _normkey(k) == _normkey(table_name) and isinstance(v, dict)), None)
    if wrapper_key is None:
        return parsed
    nested = parsed.pop(wrapper_key)
    return {**parsed, **nested}


def _coerce_table_value(table_name: str, parsed: Any) -> list:
    """Loose JSON mode drops the array wrapper in several ways, all observed in
    practice: a table-name-keyed wrapper ({"Tasking": [...]}), a single row
    collapsed straight to a bare object (most common), or — worst case — the
    model hallucinating an entire multi-table document instead of the one
    table asked for (e.g. {"MetaData": {...}, "Phase Info": [...], "Tasks":
    [...]}). Only ever returns [parsed] as "one row" when most of its keys are
    real properties of that table's row schema; otherwise treats it as no
    usable output rather than exporting a row full of nonsense keys that
    would just trip gate 1 on every field."""
    if isinstance(parsed, list):
        return parsed
    if not isinstance(parsed, dict):
        return []

    for k, v in parsed.items():
        if isinstance(v, list) and k.strip().lower() == table_name.strip().lower():
            return v

    list_values = [v for v in parsed.values() if isinstance(v, list)]
    if len(list_values) == 1 and len(parsed) <= 3:
        return list_values[0]

    row_props = _row_property_names(table_name)
    row_props_norm = {_normkey(p) for p in row_props}
    overlap = len({_normkey(k) for k in parsed.keys()} & row_props_norm)
    if row_props and overlap >= max(1, len(row_props) // 2):
        return [parsed]

    return []


def call_model(table_name: str, nodes: list[AnnotatedNode], model: str = DEFAULT_MODEL, retry_note: str | None = None) -> Any:
    if not nodes:
        return _empty_value(table_name)
    trigger = None
    for a in nodes:
        if a.entities.triggers:
            trigger = a.entities.triggers[0]
            break
    source_text = _concat_source(nodes)
    messages = _build_messages(table_name, source_text, trigger)
    if retry_note:
        messages.append({"role": "user", "content": f"Your previous answer had validation errors, fix them:\n{retry_note}"})

    resp = None
    if STRICT_SCHEMA_DECODING:
        schema = _schema_for_table(table_name)
        resp = _chat_with_timeout(model, messages, schema, SCHEMA_CALL_TIMEOUT_SECONDS)
        if resp is None:
            print(f"[generate] table '{table_name}': schema-locked call exceeded {SCHEMA_CALL_TIMEOUT_SECONDS}s, falling back to JSON mode")

    if resp is None:
        resp = _ollama().chat(model=model, messages=_json_mode_messages(table_name, messages), format="json", options={"temperature": 0})

    content = resp["message"]["content"]
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return _empty_value(table_name)

    if table_name == "MetaData":
        if not isinstance(parsed, dict):
            return {}
        return _canonicalize_row_keys(table_name, _unwrap_self_named_key(table_name, parsed))

    rows = parsed if isinstance(parsed, list) else _coerce_table_value(table_name, parsed)
    return [_canonicalize_row_keys(table_name, row) for row in rows]


def _leaf_paths(node: Any, prefix: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _leaf_paths(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            yield from _leaf_paths(item, f"{prefix}[{i}]")
    else:
        yield prefix, node


def _join_table_path(table_name: str, leaf_path: str) -> str:
    if not leaf_path:
        return f"$.{table_name}"
    if leaf_path.startswith("["):
        return f"$.{table_name}{leaf_path}"
    return f"$.{table_name}.{leaf_path}"


def evidence_check(table_name: str, value: Any, nodes: list[AnnotatedNode], normalizer: Normalizer) -> dict[str, dict]:
    """Returns field_path -> {"source": "span"|"rule", "sourceNode": str} for paths the
    schema-level walker in validity_gates.py will look up (paths match validity_gates.py's
    "$.<table>[<i>].<field>" / "$.<table>.<field>" convention exactly)."""
    # Several distinct lines can share one node_id (e.g. segment.py tags every
    # pre-paragraph-1 header line "MetaData"), so this must accumulate text per
    # id rather than overwrite — a plain dict comprehension here would silently
    # keep only the last line sharing an id and lose the rest for span matching.
    node_lookup: dict[str, str] = {}
    for a in nodes:
        node_lookup[a.node.node_id] = node_lookup.get(a.node.node_id, "") + " " + a.node.text.lower()
    provenance: dict[str, dict] = {}

    for leaf_path, leaf_value in _leaf_paths(value):
        if leaf_value is None or leaf_value == "":
            continue
        full_path = _join_table_path(table_name, leaf_path)
        text_value = str(leaf_value)
        field_name = re.split(r"[.\[]", leaf_path)[-1] if leaf_path else ""

        matched_node = None
        for node_id, text in node_lookup.items():
            if text_value.lower() in text:
                matched_node = node_id
                break
        if matched_node:
            provenance[full_path] = {"source": "span", "sourceNode": matched_node}
            continue

        # rule-based transforms: DTG reformatting / unit canonicalization / int-code
        # lookup all change the surface form on purpose, so a direct substring
        # match against the raw source text is not expected.
        from .normalize import DTG_FIELD_NAMES, UNIT_FIELD_NAMES, INT_CODE_FIELD_NAMES

        if field_name in DTG_FIELD_NAMES:
            digits = re.sub(r"[^0-9A-Z]", "", text_value.upper())
            for node_id, text in node_lookup.items():
                if digits[:6] and digits[:6] in re.sub(r"[^0-9A-Z]", "", text.upper()):
                    provenance[full_path] = {"source": "rule", "sourceNode": node_id}
                    break
        elif field_name in UNIT_FIELD_NAMES:
            canonical, _ = normalizer.normalize_unit(text_value)
            if canonical and not canonical.startswith("UNRESOLVED"):
                for node_id, text in node_lookup.items():
                    if any(alias.lower() in text for alias in [text_value] + _aliases_for(normalizer, canonical)):
                        provenance[full_path] = {"source": "rule", "sourceNode": node_id}
                        break
        elif field_name in INT_CODE_FIELD_NAMES:
            # the code's *label* (e.g. "Capture" for Task=2) is what's expected to
            # appear in the source text, not the digit itself
            label = INT_CODE_FIELD_NAMES[field_name].get(str(leaf_value))
            if label:
                for node_id, text in node_lookup.items():
                    if label.lower() in text:
                        provenance[full_path] = {"source": "rule", "sourceNode": node_id}
                        break

    return provenance


def _aliases_for(normalizer: Normalizer, unit_ref: str) -> list[str]:
    for u in normalizer.registry.orbat["units"]:
        if u["unitRef"] == unit_ref:
            return u.get("aliases", []) + [unit_ref]
    return [unit_ref]


if __name__ == "__main__":
    import argparse

    # Run this as a module, not a script:
    #     python -m LLM_Parsing.oodb_pipeline.generate --help
    # The package's imports are relative, so executing the file directly
    # has no parent package and cannot resolve them.
    from .ingest import ingest
    from .segment import segment
    from .entity_pass import annotate

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path")
    ap.add_argument("--table", default="Tasking", choices=TABLE_NAMES)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    result = ingest(args.path)
    nodes = segment(result.raw_text)
    annotated = annotate(nodes)
    table_nodes = [a for a in annotated if args.table in a.node.tables]
    value = call_model(args.table, table_nodes, model=args.model)
    print(json.dumps(value, indent=2))
    prov = evidence_check(args.table, value, table_nodes, Normalizer())
    print(json.dumps(prov, indent=2))
