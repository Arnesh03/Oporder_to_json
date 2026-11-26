from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
try:
    from .config import PREDS_DIR, ROOT_DIR, SCHEMA_JSON_PATH
    from .db import save_opord_document
    from .utils import parse_llm_json
except ImportError:
    from LLM_Parsing.config import PREDS_DIR, ROOT_DIR, SCHEMA_JSON_PATH
    from LLM_Parsing.db import save_opord_document
    from LLM_Parsing.utils import parse_llm_json

from .retriever import get_context
from .new_validators import validate_report
from .llm_client import generate_opord_json

DATA_OPORDS_DIR = ROOT_DIR / "data" / "opords"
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
      - "example_battalion_opord.txt"  (from data/opords/)
      - absolute/relative paths
      - .txt or .docx
    """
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
        raise FileNotFoundError(f"OPORD file not found: {filename_or_path}")

    doc_id = p.stem

    if p.suffix.lower() == ".txt":
        return doc_id, _read_text_file(p)
    if p.suffix.lower() == ".docx":
        return doc_id, _read_docx_file(p)

    # fallback: treat as text
    return doc_id, _read_text_file(p)


def _extract_json_text(raw: str) -> str:
    """
    Extracts the outer JSON object ({...}) or array ([...]) from raw LLM output,
    ignoring conversational prefixes, markdown fences, and trailing notes.
    """
    s = raw.strip()

    first_brace = s.find("{")
    last_brace = s.rfind("}")
    first_bracket = s.find("[")
    last_bracket = s.rfind("]")

    candidates = []
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        candidates.append((first_brace, last_brace + 1))
    if first_bracket != -1 and last_bracket != -1 and last_bracket > first_bracket:
        candidates.append((first_bracket, last_bracket + 1))

    if candidates:
        candidates.sort(key=lambda x: x[0])
        start, end = candidates[0]
        return s[start:end].strip()

    # Fallback to fence strip if brackets not found
    if s.lower().startswith("```json"):
        s = s[7:].strip()
    if s.startswith("```"):
        s = s[3:].strip()
    if s.endswith("```"):
        s = s[:-3].strip()

    return s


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


# def _save_to_db(
#     doc_id: str,
#     model_name: str,
#     obj: dict,
#     is_valid: bool,
#     errors: list[str],
#     warnings: list[str],
# ) -> int:
#     conn = sqlite3.connect(str(DB_PATH))
#     try:
#         _ensure_db_schema(conn)
#         cur = conn.cursor()
#         cur.execute(
#             """
#             INSERT INTO opord_runs (
#                 doc_id, model_name, json_output, is_valid, validation_errors, validation_warnings, created_at
#             ) VALUES (?, ?, ?, ?, ?, ?, datetime('now'))
#             """,
#             (
#                 doc_id,
#                 model_name,
#                 json.dumps(obj, ensure_ascii=False),
#                 1 if is_valid else 0,
#                 json.dumps(errors, ensure_ascii=False),
#                 json.dumps(warnings, ensure_ascii=False),
#             ),
#         )
#         rid = cur.lastrowid
#         conn.commit()
#         return rid
def _save_to_db(
    doc_id: str,
    model_name: str,
    obj: dict,
    is_valid: bool,
    errors: list[str],
    warnings: list[str],
) -> int:
    try:
        return save_opord_document(doc_id, json.dumps(obj, ensure_ascii=False), obj, is_valid)
    except Exception as e:
        print(f"Warning: Failed to save OPORD to DB: {e}")
        return 0



def run_pipeline_for_text(
    opord_text: str,
    doc_id: str = "asr_transcript",
    k: int = 6,
    rebuild_vs: bool = False,
) -> dict[str, Any]:
    
    schema_text = SCHEMA_JSON_PATH.read_text(
        encoding="utf-8",
        errors="ignore",
    ).strip()

    query = (
        "battalion opord schema fields lexicon actions "
        "time tasks units location conversion guide"
    )

    context_chunks = get_context(
        query=query,
        k=k,
        rebuild=rebuild_vs,
    )

    raw = generate_opord_json(
        opord_text=opord_text,
        context_chunks=context_chunks,
        schema_text=schema_text,

    )

    obj = parse_llm_json(raw)

    if (
        isinstance(obj, dict)
        and "doc_id" in obj
        and obj.get("doc_id") in [None, "", "<string>"]
    ):
        obj["doc_id"] = doc_id

    ok, errors, warnings = validate_report(obj)

    if not ok:
        print("VALIDATION FAILED (SAVE-AND-MARK mode):")
        for e in errors:
            print(" -", e)

        for w in warnings:
            print(" - WARN:", w)

    model_name = (
        os.getenv("OPENROUTER_MODEL")
        or os.getenv("GROQ_MODEL")
        or os.getenv("OLLAMA_MODEL")
        or os.getenv("LLM_BACKEND")
        or "active_model"
    )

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
    doc_id, opord_text = _load_opord_text(filename_or_path)

    # Load full schema JSON text (we will pass it to the model every time)
    schema_text = SCHEMA_JSON_PATH.read_text(encoding="utf-8", errors="ignore").strip()

    # Retrieval query: keep it generic but targeted
    query = "battalion opord schema fields lexicon actions time tasks units location conversion guide"
    context_chunks = get_context(query=query, k=k, rebuild=rebuild_vs)

    # LLM call (your llm_client decides local vs api via env vars)
    raw = generate_opord_json(
        opord_text=opord_text,
        context_chunks=context_chunks,
        schema_text=schema_text,
        doc_id=doc_id,
        source_path=filename_or_path,
)

    obj = parse_llm_json(raw)

    # Ensure doc_id is present if schema has it
    if isinstance(obj, dict) and "doc_id" in obj and (obj.get("doc_id") in [None, "", "<string>"]):
        obj["doc_id"] = doc_id

    ok, errors, warnings = validate_report(obj)

    if not ok:
        print("VALIDATION FAILED (SAVE-AND-MARK mode):")
        for e in errors:
            print(" -", e)
        for w in warnings:
            print(" - WARN:", w)
    elif os.getenv("RAG_DEBUG", "0") == "1":
        if warnings:
            print("VALIDATION WARNINGS:")
            for w in warnings:
                print(" -", w)


    # Save run (model name stored from env if you want; for now use a placeholder)
    model_name = (
        os.getenv("OPENROUTER_MODEL")
        or os.getenv("GROQ_MODEL")
        or os.getenv("OLLAMA_MODEL")
        or os.getenv("LLM_BACKEND")
        or "active_model"
    )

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


    status = "PASSED" if ok else "FAILED"
    print("\n" + "=" * 80, flush=True)
    print(f" [OPORD PIPELINE] FULL EXTRACTED BATTALION JSON (Schema Validation: {status}):", flush=True)
    print("=" * 80, flush=True)
    print(json.dumps(obj, indent=2, ensure_ascii=False), flush=True)
    print("=" * 80 + "\n", flush=True)
    print(f"Saved to DB. valid={1 if ok else 0}", flush=True)

    
    if (not ok) and os.getenv("PIPELINE_STRICT", "0").strip() == "1":
        raise ValueError("Validation failed (PIPELINE_STRICT=1).")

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