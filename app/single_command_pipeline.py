import os
import json
import sqlite3
from typing import Any, List, Tuple

from jsonschema.validators import validator_for

from app.config import ROOT_DIR
from app.llm_client import llm_classify_command, generate_single_command_json
from app.logger import get_logger
from app.utils import extract_json

logger = get_logger("single_command")

SINGLE_COMMANDS_SCHEMA_DIR = ROOT_DIR / "assets" / "schema" / "single_commands"
SINGLE_CMD_DB_PATH = ROOT_DIR / "opord2json.db"

# Used when the classifier returns a bucket that has no <bucket>_schema.json
FALLBACK_SCHEMA_TEXT = '{"type": "object", "properties": {"info": {"type": "string"}}}'


def get_pg_conn():
    """
    PostgreSQL connection from PG_HOST / PG_PORT / PG_DB / PG_USER / PG_PASSWORD.
    Returns None when PG_HOST is not set; results then go to the local SQLite DB.
    """
    host = os.getenv("PG_HOST", "").strip()
    if not host:
        return None

    import psycopg2  # only needed when PostgreSQL is configured

    return psycopg2.connect(
        host=host,
        port=int(os.getenv("PG_PORT", "").strip() or "5432"),
        dbname=os.getenv("PG_DB", "").strip() or "opord2json",
        user=os.getenv("PG_USER", "").strip() or "postgres",
        password=os.getenv("PG_PASSWORD", ""),
        connect_timeout=5,
    )


def _save_to_pg(conn, raw_command: str, bucket_type: str, extracted_json: Any, is_valid: bool, validation_errors: List[str]) -> int:
    from psycopg2.extras import Json

    try:
        with conn, conn.cursor() as cur:  # `with conn` commits on success, rolls back on error
            cur.execute("""
                CREATE TABLE IF NOT EXISTS single_commands (
                    id SERIAL PRIMARY KEY,
                    raw_command TEXT,
                    bucket_type TEXT,
                    extracted_json JSONB,
                    is_valid BOOLEAN,
                    validation_errors JSONB,
                    created_at TIMESTAMPTZ DEFAULT now()
                )
            """)
            # Tables created before schema validation existed lack this column
            cur.execute("ALTER TABLE single_commands ADD COLUMN IF NOT EXISTS validation_errors JSONB")
            cur.execute(
                """
                INSERT INTO single_commands (
                    raw_command, bucket_type, extracted_json, is_valid, validation_errors
                ) VALUES (%s, %s, %s, %s, %s)
                RETURNING id
                """,
                (raw_command, bucket_type, Json(extracted_json), is_valid, Json(validation_errors)),
            )
            return cur.fetchone()[0]
    finally:
        conn.close()


def _save_to_sqlite(raw_command: str, bucket_type: str, extracted_json: Any, is_valid: bool, validation_errors: List[str]) -> int:
    conn = sqlite3.connect(str(SINGLE_CMD_DB_PATH))
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS single_commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                raw_command TEXT,
                bucket_type TEXT,
                extracted_json TEXT,
                is_valid INTEGER,
                validation_errors TEXT,
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)
        # Tables created before schema validation existed lack this column
        cur.execute("PRAGMA table_info(single_commands)")
        if "validation_errors" not in {row[1] for row in cur.fetchall()}:
            cur.execute("ALTER TABLE single_commands ADD COLUMN validation_errors TEXT")
        cur.execute(
            """
            INSERT INTO single_commands (
                raw_command, bucket_type, extracted_json, is_valid, validation_errors
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                raw_command,
                bucket_type,
                json.dumps(extracted_json, ensure_ascii=False),
                1 if is_valid else 0,
                json.dumps(validation_errors, ensure_ascii=False),
            ),
        )
        rid = cur.lastrowid
        conn.commit()
        return rid
    finally:
        conn.close()


def _save_single_command_to_db(
    raw_command: str,
    bucket_type: str,
    extracted_json: Any,
    is_valid: bool,
    validation_errors: List[str],
) -> int:
    """Saves to PostgreSQL when PG_HOST is set, otherwise to the local SQLite DB. Returns the row id."""
    conn = get_pg_conn()
    if conn is not None:
        return _save_to_pg(conn, raw_command, bucket_type, extracted_json, is_valid, validation_errors)
    return _save_to_sqlite(raw_command, bucket_type, extracted_json, is_valid, validation_errors)


def _get_schema_text(bucket_type: str) -> str:
    """Returns the schema text for the given bucket type, or a default."""
    bucket_name = bucket_type.lower().replace("-", "_")
    schema_path = SINGLE_COMMANDS_SCHEMA_DIR / f"{bucket_name}_schema.json"

    if schema_path.exists():
        return schema_path.read_text(encoding="utf-8")

    # Fallback default schema
    return FALLBACK_SCHEMA_TEXT


def _get_constraints_text(bucket_type: str) -> str:
    """Returns the constraints md text for the given bucket type, or empty string."""
    bucket_name = bucket_type.lower().replace("-", "_")
    constraints_path = SINGLE_COMMANDS_SCHEMA_DIR / f"{bucket_name}_constraints.md"

    if constraints_path.exists():
        return constraints_path.read_text(encoding="utf-8")
    return ""


def _schema_errors(data: Any, schema_text: str) -> List[str]:
    """Validates extracted data against the bucket's JSON schema; returns readable error strings."""
    schema = json.loads(schema_text)
    validator = validator_for(schema)(schema)
    return [f"{e.json_path}: {e.message}" for e in sorted(validator.iter_errors(data), key=lambda e: e.json_path)]


def run_single_command_detailed(command_text: str, classify_fallback: bool = True) -> dict:
    """
    Runs the pipeline for a single command and returns everything a caller may show:
    bucket, extracted JSON, validity, validation errors, fallback-schema flag, DB row id / error.
    classify_fallback=False makes LLM/API errors during classification raise instead of defaulting to MOVE.
    """
    # Step 1: Classify
    bucket_type = llm_classify_command(command_text, fallback=classify_fallback)  #run using llm so defined in llm_client.py

    # Step 2: Extract JSON based on schema and constraints
    schema_text = _get_schema_text(bucket_type)
    constraints_text = _get_constraints_text(bucket_type)

    raw_json_str = generate_single_command_json(command_text, schema_text, constraints_text, bucket_type) #generate json using llm so defined in llm_client.py

    # Step 3: Parse (tolerating markdown fences / stray text) and validate against the bucket schema
    try:
        extracted_data = extract_json(raw_json_str)
    except json.JSONDecodeError as e:
        extracted_data = {"raw_output": raw_json_str.strip()}
        validation_errors = [f"Model output is not valid JSON: {e}"]
    else:
        validation_errors = _schema_errors(extracted_data, schema_text)

    is_valid = not validation_errors
    if not is_valid:
        logger.warning("%s output failed validation: %s", bucket_type, "; ".join(validation_errors))

    # Save to DB (a DB failure never blocks returning the result)
    row_id, db_error = None, None
    try:
        row_id = _save_single_command_to_db(command_text, bucket_type, extracted_data, is_valid, validation_errors)
    except Exception as e:
        db_error = str(e)
        logger.warning("Failed to save to DB: %s", e)

    return {
        "bucket": bucket_type,
        "extracted": extracted_data,
        "is_valid": is_valid,
        "validation_errors": validation_errors,
        "used_fallback_schema": schema_text == FALLBACK_SCHEMA_TEXT,
        "row_id": row_id,
        "db_error": db_error,
    }


def run_single_command_pipeline(command_text: str) -> Tuple[str, dict]:
    """
    Runs the pipeline for a single command.
    Returns a tuple of (bucket_type, extracted_json).
    """
    result = run_single_command_detailed(command_text)
    return result["bucket"], result["extracted"]
