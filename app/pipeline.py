"""Runtime entry points for the DB-from-Op-Order (v2) schema.

The v1 nested-battalion path — single call, staged, per-unit agents and hybrid — was retired on
21 November 2026 and now lives under legacy/v1/. What remains here is the shared plumbing
(loading an order, writing the run log and the prediction files) and the table pipeline.
"""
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
from .llm_client import active_model_name
from .logger import get_logger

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


def _resolve_opord_path(filename_or_path: str) -> Path:
    """Where _load_opord_text looks, but returning the file rather than its text.

    The grounded pipeline segments the document itself — it needs the outline, which a flat
    string has already thrown away — so it needs the path, not the text.
    """
    p = Path(filename_or_path)
    if not p.exists():
        candidates = [DATA_OPORDS_DIR / filename_or_path]
        name = Path(filename_or_path).stem
        candidates += [ASSETS_EXAMPLES_DIR / name / f"{name}.docx",
                       ASSETS_EXAMPLES_DIR / name / f"{name}.txt"]
        p = next((c for c in candidates if c.exists()), p)
    if not p.exists():
        raise FileNotFoundError(f"OPORD file not found: {filename_or_path}")
    return p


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

def run_table_pipeline_for_text(text: str, doc_id: str = "pasted_text") -> dict[str, Any]:
    """The table pipeline over text pasted into the console rather than a .docx."""
    from .schema_v2 import validate as validate_v2
    from .table_agents import run_table_agents

    t0 = time.time()
    logger.info("TABLE-AGENT START — pasted text, %d chars, doc_id=%s", len(text or ""), doc_id)
    obj = run_table_agents(text or "", doc_id=doc_id)
    ok, errors, warnings = validate_v2(obj)
    model_name = active_model_name()
    rid = _save_to_db(doc_id=doc_id, model_name=model_name, obj=obj,
                      is_valid=ok, errors=errors, warnings=warnings)
    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(doc_id=doc_id, rid=rid, model_name=model_name, obj=obj,
                          ok=ok, errors=errors, warnings=warnings)
    logger.info("TABLE-AGENT COMPLETE — valid=%s, run_id=%d, elapsed=%.2fs", ok, rid, time.time() - t0)
    return obj


def run_grounded_pipeline_for_file(filename_or_path: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Extract into the ten tables paragraph by paragraph, returning (record, mapping).

    The record is exactly the ten tables, so it validates, saves and scores like any other. The
    mapping is the second half of the result and has no place in the record: it says which
    paragraph of the order each cell was read from, and which paragraphs produced nothing.
    """
    from .grounded import run as run_grounded

    t0 = time.time()
    logger.info("=" * 60)
    logger.info("GROUNDED START — input=%s", filename_or_path)
    path = _resolve_opord_path(filename_or_path)
    doc_id = path.stem
    obj, mapping = run_grounded(str(path), doc_id=doc_id)

    from .schema_v2 import validate as validate_v2
    ok, errors, warnings = validate_v2(obj)
    model_name = active_model_name()
    rid = _save_to_db(doc_id=doc_id, model_name=model_name, obj=obj,
                      is_valid=ok, errors=errors, warnings=warnings)
    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(doc_id=doc_id, rid=rid, model_name=model_name, obj=obj,
                          ok=ok, errors=errors, warnings=warnings)
        d = PREDS_DIR / doc_id
        with open(d / f"{rid:06d}__{_safe_name(model_name)}__mapping.json", "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
    logger.info("GROUNDED COMPLETE — doc_id=%s, valid=%s, run_id=%d, elapsed=%.2fs",
                doc_id, ok, rid, time.time() - t0)
    logger.info("=" * 60)
    return obj, mapping


def run_grounded_pipeline_for_text(text: str, doc_id: str = "pasted_text") -> tuple[dict, dict]:
    """The same, over text pasted into the console. The outline is then read from the text's own
    numbering, since pasted text carries no Word styles."""
    from .grounded import run as run_grounded
    from .schema_v2 import validate as validate_v2

    obj, mapping = run_grounded(text or "", doc_id=doc_id)
    ok, errors, warnings = validate_v2(obj)
    model_name = active_model_name()
    rid = _save_to_db(doc_id=doc_id, model_name=model_name, obj=obj,
                      is_valid=ok, errors=errors, warnings=warnings)
    logger.info("GROUNDED COMPLETE — pasted text, valid=%s, run_id=%d", ok, rid)
    return obj, mapping


def run_table_pipeline_for_file(filename_or_path: str) -> dict[str, Any]:
    """Extract into the ten DB-from-Op-Order tables, one model call per table.

    This is the v2 schema path. It does not share the v1 normaliser or validator: those are
    written against the nested battalion schema, and the ten tables are flat, typed and coded
    differently. Validation is app.schema_v2.validate, which checks cardinality, the declared
    attribute types and the codes the specification lists.
    """
    t0 = time.time()
    logger.info("=" * 60)
    logger.info("TABLE-AGENT START — input=%s", filename_or_path)

    doc_id, opord_text = _load_opord_text(filename_or_path)
    logger.info("Loaded %d chars for doc_id=%s", len(opord_text), doc_id)

    from .schema_v2 import validate as validate_v2
    from .table_agents import run_table_agents

    llm_t0 = time.time()
    obj = run_table_agents(opord_text, doc_id=doc_id)
    logger.info("All ten table passes complete in %.2fs", time.time() - llm_t0)

    ok, errors, warnings = validate_v2(obj)
    logger.info("Validation result: ok=%s, errors=%d, warnings=%d", ok, len(errors), len(warnings))
    for e in errors:
        logger.warning("  Error: %s", e)
    for w in warnings[:20]:
        logger.warning("  Warning: %s", w)

    model_name = active_model_name()
    rid = _save_to_db(doc_id=doc_id, model_name=model_name, obj=obj,
                      is_valid=ok, errors=errors, warnings=warnings)
    if os.getenv("SAVE_PRED_FILES", "1").strip() == "1":
        _write_pred_files(doc_id=doc_id, rid=rid, model_name=model_name, obj=obj,
                          ok=ok, errors=errors, warnings=warnings)

    logger.info("TABLE-AGENT COMPLETE — doc_id=%s, valid=%s, run_id=%d, elapsed=%.2fs",
                doc_id, ok, rid, time.time() - t0)
    logger.info("=" * 60)
    return obj

