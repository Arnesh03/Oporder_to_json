from __future__ import annotations

import json
import sqlite3
import time

import os
from pathlib import Path
from typing import Any
import re
from app.config import PREDS_DIR

from .config import ROOT_DIR, SCHEMA_JSON_PATH
from .retriever import get_context
from .new_validators import normalize_document, validate_report
from .llm_client import generate_opord_json, active_model_name
from .logger import get_logger
from .utils import extract_json

logger = get_logger("pipeline")



DATA_OPORDS_DIR = ROOT_DIR / "legacy" / "data" / "opords"
ASSETS_EXAMPLES_DIR = ROOT_DIR / "assets" / "examples"
DB_PATH = ROOT_DIR / "opord2json.db"

def _read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore").strip()


def _read_docx_file(path: Path) -> str:
    # Optional: only needed if you pass .docx files
    try:
        import docx  # python-docx
    except Exception as e:
        raise RuntimeError(
            "You are trying to read a .docx, but python-docx is not installed. "
            "Run: uv add python-docx"
        ) from e

    d = docx.Document(str(path))
    lines = []
    for p in d.paragraphs:
        t = (p.text or "").strip()
        if t:
            lines.append(t)
    return "\n".join(lines).strip()


def _load_opord_text(filename_or_path: str) -> tuple[str, str]:
    """
    Returns: (doc_id, opord_text)

    Accepts:
      - "example_battalion_opord.txt"  (from legacy/data/opords/)
      - absolute/relative paths
      - .txt or .docx
    """
    logger.info("Loading OPORD text from: %s", filename_or_path)
    p = Path(filename_or_path)

    # If user passed only a filename, try common locations
    if not p.exists():
        p1 = DATA_OPORDS_DIR / filename_or_path
        if p1.exists():
            p = p1
        else:
            # If filename matches an example folder under assets/examples, try:
            # assets/examples/<NAME>/<NAME>.docx
            # assets/examples/<NAME>/<NAME>.txt
            name = Path(filename_or_path).stem
            p2_docx = ASSETS_EXAMPLES_DIR / name / f"{name}.docx"
            p2_txt = ASSETS_EXAMPLES_DIR / name / f"{name}.txt"
            if p2_docx.exists():
                p = p2_docx
            elif p2_txt.exists():
                p = p2_txt

    if not p.exists():
        logger.error("OPORD file not found: %s", filename_or_path)
        raise FileNotFoundError(f"OPORD file not found: {filename_or_path}")

    doc_id = p.stem
    logger.info("Resolved file: %s  (doc_id=%s, format=%s)", p, doc_id, p.suffix)

    if p.suffix.lower() == ".txt":
        text = _read_text_file(p)
        logger.info("Loaded .txt file — %d chars", len(text))
        return doc_id, text
    if p.suffix.lower() == ".docx":
        text = _read_docx_file(p)
        logger.info("Loaded .docx file — %d chars", len(text))
        return doc_id, text

    # fallback: treat as text
    text = _read_text_file(p)
    logger.info("Loaded file (fallback text) — %d chars", len(text))
    return doc_id, text


def _ensure_db_schema(conn: sqlite3.Connection) -> None:
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS opord_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id TEXT,
            model_name TEXT,
            json_output TEXT,
            is_valid INTEGER DEFAULT 0,
            validation_errors TEXT,
            validation_warnings TEXT,
            created_at TEXT
        )
        """
    )

    cur.execute("PRAGMA table_info(opord_runs)")
    cols = {row[1] for row in cur.fetchall()}
    wanted = {
        "is_valid": "INTEGER DEFAULT 0",
        "validation_errors": "TEXT",
        "validation_warnings": "TEXT",
        "created_at": "TEXT",
    }
    for c, typ in wanted.items():
        if c not in cols:
            cur.execute(f"ALTER TABLE opord_runs ADD COLUMN {c} {typ}")
    conn.commit()


def _save_to_db(
    doc_id: str,
    model_name: str,
    obj: dict,
    is_valid: bool,
    errors: list[str],
    warnings: list[str],
) -> int:
    logger.info("Saving to SQLite: doc_id=%s, model=%s, valid=%s", doc_id, model_name, is_valid)
    conn = sqlite3.connect(str(DB_PATH))
    try:
        _ensure_db_schema(conn)
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO opord_runs (
                doc_id, model_name, json_output, is_valid, validation_errors, validation_warnings, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                doc_id,
                model_name,
                json.dumps(obj, ensure_ascii=False),
                1 if is_valid else 0,
                json.dumps(errors, ensure_ascii=False),
                json.dumps(warnings, ensure_ascii=False),
            ),
        )
        rid = cur.lastrowid
        conn.commit()
        logger.info("Saved run to DB: run_id=%d", rid)
        return rid
    finally:
        conn.close()



def run_pipeline_for_text(
    opord_text: str,
    doc_id: str = "asr_transcript",
    k: int = 6,
    rebuild_vs: bool = False,
) -> dict[str, Any]:
    t0 = time.time()
    logger.info("═" * 60)
    logger.info("PIPELINE START (text mode) — doc_id=%s, k=%d", doc_id, k)
    logger.info("Input text length: %d chars", len(opord_text))

    schema_text = SCHEMA_JSON_PATH.read_text(
        encoding="utf-8",
        errors="ignore",
    ).strip()
    logger.info("Schema loaded — %d chars", len(schema_text))

    query = (
        "battalion opord schema fields lexicon actions "
        "time tasks units location conversion guide"
    )

    logger.info("Retrieving RAG context (k=%d)...", k)
    context_chunks = get_context(
        query=query,
        k=k,
        rebuild=rebuild_vs,
    )
    logger.info("RAG context retrieved — %d chunks", len(context_chunks))

    logger.info("Calling LLM for JSON generation...")
    llm_t0 = time.time()
    raw = generate_opord_json(
        opord_text=opord_text,
        context_chunks=context_chunks,
        schema_text=schema_text,
        doc_id=doc_id,
    )
    logger.info("LLM response received — %d chars in %.2fs", len(raw), time.time() - llm_t0)

    obj = extract_json(raw)
    logger.info("JSON parsed successfully — %d top-level keys", len(obj) if isinstance(obj, dict) else 0)

    if (
        isinstance(obj, dict)
        and "doc_id" in obj
        and obj.get("doc_id") in [None, "", "<string>"]
    ):
        obj["doc_id"] = doc_id

    # Say a correct answer in the lexicon's words before judging it, so an extraction isn't failed
    # for spelling ("occupies" where the lexicon says "occupy") or for naming a field the schema
    # spells differently. The run is saved after this, so the stored JSON is the normalised one.
    obj = normalize_document(obj)

    logger.info("Running validation...")
    ok, errors, warnings = validate_report(obj)
    logger.info("Validation result: ok=%s, errors=%d, warnings=%d", ok, len(errors), len(warnings))

    if not ok:
        logger.warning("VALIDATION FAILED (SAVE-AND-MARK mode)")
        print("VALIDATION FAILED (SAVE-AND-MARK mode):")
        for e in errors:
            logger.warning("  Error: %s", e)
            print(" -", e)

        for w in warnings:
            logger.warning("  Warning: %s", w)
            print(" - WARN:", w)

    model_name = active_model_name()

    rid = _save_to_db(
        doc_id=doc_id,
        model_name=model_name,
        obj=obj,
        is_valid=ok,
        errors=errors,
        warnings=warnings,
    )

    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(
            doc_id=doc_id,
            rid=rid,
            model_name=model_name,
            obj=obj,
            ok=ok,
            errors=errors,
            warnings=warnings,
        )

    elapsed = time.time() - t0
    logger.info("PIPELINE COMPLETE (text mode) — doc_id=%s, valid=%s, run_id=%d, elapsed=%.2fs", doc_id, ok, rid, elapsed)
    logger.info("═" * 60)
    return obj

def run_pipeline_for_file(filename_or_path: str, k: int = 6, rebuild_vs: bool = False) -> dict[str, Any]:
    """
    1) Load OPORD text
    2) Retrieve doctrine/guides from vector store
    3) Call LLM to generate JSON
    4) Parse JSON
    5) Validate shape + schema/lexicon
    6) Save result
    """
    t0 = time.time()
    logger.info("═" * 60)
    logger.info("PIPELINE START (file mode) — input=%s, k=%d", filename_or_path, k)

    doc_id, opord_text = _load_opord_text(filename_or_path)

    # Load full schema JSON text (we will pass it to the model every time)
    schema_text = SCHEMA_JSON_PATH.read_text(encoding="utf-8", errors="ignore").strip()
    logger.info("Schema loaded — %d chars", len(schema_text))

    # Retrieval query: keep it generic but targeted
    query = "battalion opord schema fields lexicon actions time tasks units location conversion guide"
    logger.info("Retrieving RAG context (k=%d)...", k)
    context_chunks = get_context(query=query, k=k, rebuild=rebuild_vs)
    logger.info("RAG context retrieved — %d chunks, total %d chars", len(context_chunks), sum(len(c) for c in context_chunks))

    # LLM call (your llm_client decides local vs api via env vars)
    logger.info("Calling LLM for JSON generation...")
    llm_t0 = time.time()
    raw = generate_opord_json(
        opord_text=opord_text,
        context_chunks=context_chunks,
        schema_text=schema_text,
        doc_id=doc_id,
        source_path=filename_or_path,
    )
    logger.info("LLM response received — %d chars in %.2fs", len(raw), time.time() - llm_t0)

    obj = extract_json(raw)
    logger.info("JSON parsed successfully — %d top-level keys", len(obj) if isinstance(obj, dict) else 0)

    # Ensure doc_id is present if schema has it
    if isinstance(obj, dict) and "doc_id" in obj and (obj.get("doc_id") in [None, "", "<string>"]):
        obj["doc_id"] = doc_id

    # Say a correct answer in the lexicon's words before judging it, so an extraction isn't failed
    # for spelling ("occupies" where the lexicon says "occupy") or for naming a field the schema
    # spells differently. The run is saved after this, so the stored JSON is the normalised one.
    obj = normalize_document(obj)

    logger.info("Running validation...")
    ok, errors, warnings = validate_report(obj)
    logger.info("Validation result: ok=%s, errors=%d, warnings=%d", ok, len(errors), len(warnings))

    if not ok:
        logger.warning("VALIDATION FAILED (SAVE-AND-MARK mode)")
        print("VALIDATION FAILED (SAVE-AND-MARK mode):")
        for e in errors:
            logger.warning("  Error: %s", e)
            print(" -", e)
        for w in warnings:
            logger.warning("  Warning: %s", w)
            print(" - WARN:", w)
    elif os.getenv("RAG_DEBUG", "0") == "1":
        if warnings:
            print("VALIDATION WARNINGS:")
            for w in warnings:
                print(" -", w)


    # Save run under the active backend's model (e.g. OPENROUTER_MODEL when LLM_BACKEND=openrouter, "gold" for gold)
    model_name = active_model_name()

    rid = _save_to_db(
        doc_id=doc_id,
        model_name=model_name,
        obj=obj,
        is_valid=ok,
        errors=errors,
        warnings=warnings,
    )

    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(
            doc_id=doc_id,
            rid=rid,
            model_name=model_name,
            obj=obj,
            ok=ok,
            errors=errors,
            warnings=warnings,
        )


    if os.getenv("QUIET", "0") != "1":
        status = "PASSED" if ok else "FAILED"
        print(f"Schema validation {status}. Final JSON:")
        print(json.dumps(obj, indent=2, ensure_ascii=False))
        print(f"Saved to DB. valid={1 if ok else 0}")

    
    if (not ok) and os.getenv("PIPELINE_STRICT", "0").strip() == "1":
        raise ValueError("Validation failed (PIPELINE_STRICT=1).")

    elapsed = time.time() - t0
    logger.info("PIPELINE COMPLETE (file mode) — doc_id=%s, valid=%s, run_id=%d, elapsed=%.2fs", doc_id, ok, rid, elapsed)
    logger.info("═" * 60)
    return obj



def _safe_name(s: str) -> str:
    s = (s or "").strip()
    s = s.replace("/", "__").replace(":", "__")
    s = re.sub(r"[^a-zA-Z0-9_.-]+", "_", s)
    return s[:120] if len(s) > 120 else s

def _write_pred_files(doc_id: str, rid: int, model_name: str, obj: dict, ok: bool, errors: list[str], warnings: list[str]) -> None:
    d = PREDS_DIR / doc_id
    d.mkdir(parents=True, exist_ok=True)

    mn = _safe_name(model_name)
    base = f"{rid:06d}__{mn}"

    pred_path = d / f"{base}__pred.json"
    rep_path  = d / f"{base}__report.json"

    with open(pred_path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)

    report = {
        "run_id": rid,
        "doc_id": doc_id,
        "model_name": model_name,
        "is_valid": bool(ok),
        "errors": errors,
        "warnings": warnings,
    }
    with open(rep_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logger.info("Prediction files saved: %s, %s", pred_path.name, rep_path.name)

def run_multicall_pipeline_for_file(filename_or_path: str) -> dict[str, Any]:
    """Extract one OPORD in four staged passes instead of a single whole-document request.

    Same inputs, same schema and same checks as run_pipeline_for_file — only the generation
    strategy differs. One request has to fit the prompt and the entire answer in one context
    window, which is what truncated long orders and made whole sections go missing; four smaller
    requests each have room, and the merger starts from the full schema template so no top-level
    key can be absent by accident.
    """
    t0 = time.time()
    logger.info("=" * 60)
    logger.info("MULTICALL START — input=%s", filename_or_path)

    doc_id, opord_text = _load_opord_text(filename_or_path)
    logger.info("Loaded %d chars for doc_id=%s", len(opord_text), doc_id)

    from .multicall import run_multicall_for_text

    llm_t0 = time.time()
    obj = run_multicall_for_text(
        text=opord_text,
        doc_id=doc_id,
        backend=os.getenv("LLM_BACKEND", "ollama").strip().lower(),
        save_artifacts=False,
    )
    logger.info("All stages complete in %.2fs", time.time() - llm_t0)

    if isinstance(obj, dict) and obj.get("doc_id") in (None, "", "<string>"):
        obj["doc_id"] = doc_id

    # Identical tail to the single-call path, so a staged run is scored, normalised, stored and
    # rendered exactly like any other — the two strategies stay comparable.
    obj = normalize_document(obj)
    ok, errors, warnings = validate_report(obj)
    logger.info("Validation result: ok=%s, errors=%d, warnings=%d", ok, len(errors), len(warnings))
    if not ok:
        for e in errors:
            logger.warning("  Error: %s", e)
        for w in warnings:
            logger.warning("  Warning: %s", w)

    model_name = active_model_name()
    rid = _save_to_db(doc_id=doc_id, model_name=model_name, obj=obj,
                      is_valid=ok, errors=errors, warnings=warnings)
    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(doc_id=doc_id, rid=rid, model_name=model_name, obj=obj,
                          ok=ok, errors=errors, warnings=warnings)

    logger.info("MULTICALL COMPLETE — doc_id=%s, valid=%s, run_id=%d, elapsed=%.2fs",
                doc_id, ok, rid, time.time() - t0)
    logger.info("=" * 60)
    return obj
