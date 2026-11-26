"""
app/db.py
----------
Unified database persistence layer for TTCI microservice.
Supports SQLite (default offline) and PostgreSQL (networked) with automatic fallback.
"""

from __future__ import annotations
import json
import sqlite3
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

try:
    from .config import (
        DB_TYPE, SQLITE_DB_PATH,
        PG_DB, PG_USER, PG_PASSWORD, PG_HOST, PG_PORT
    )
except ImportError:
    from LLM_Parsing.config import (
        DB_TYPE, SQLITE_DB_PATH,
        PG_DB, PG_USER, PG_PASSWORD, PG_HOST, PG_PORT
    )

logger = logging.getLogger("TTCI-DB")

def _get_sqlite_conn() -> sqlite3.Connection:
    SQLITE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(SQLITE_DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn

def _get_pg_conn():
    import psycopg2
    return psycopg2.connect(
        dbname=PG_DB,
        user=PG_USER,
        password=PG_PASSWORD,
        host=PG_HOST,
        port=PG_PORT,
        connect_timeout=3
    )

def init_db():
    """Initializes tables in both SQLite and/or PostgreSQL."""
    # 1. SQLite initialization
    try:
        with _get_sqlite_conn() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS single_commands (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    raw_command TEXT,
                    bucket_type TEXT,
                    extracted_json TEXT,
                    is_valid BOOLEAN,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS opord_documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_name TEXT,
                    raw_text TEXT,
                    extracted_json TEXT,
                    is_valid BOOLEAN,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.commit()
            logger.info(f"Initialized SQLite database at {SQLITE_DB_PATH}")
    except Exception as e:
        logger.error(f"Failed to initialize SQLite database: {e}")

    # 2. PostgreSQL initialization (if requested)
    if DB_TYPE == "postgres":
        try:
            conn = _get_pg_conn()
            try:
                cur = conn.cursor()
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS single_commands (
                        id SERIAL PRIMARY KEY,
                        raw_command TEXT,
                        bucket_type TEXT,
                        extracted_json JSONB,
                        is_valid BOOLEAN,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS opord_documents (
                        id SERIAL PRIMARY KEY,
                        doc_name TEXT,
                        raw_text TEXT,
                        extracted_json JSONB,
                        is_valid BOOLEAN,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                conn.commit()
                logger.info(f"Initialized PostgreSQL database at {PG_HOST}:{PG_PORT}/{PG_DB}")
            finally:
                conn.close()
        except Exception as e:
            logger.warning(f"PostgreSQL init failed ({e}). Falling back to SQLite for runtime persistence.")

def save_single_command(
    raw_command: str,
    bucket_type: str,
    extracted_json: Dict[str, Any],
    is_valid: bool
) -> int:
    """Saves single command extraction to DB, automatically handling failover."""
    json_str = json.dumps(extracted_json, ensure_ascii=False)
    
    # Try PostgreSQL if configured
    if DB_TYPE == "postgres":
        try:
            import psycopg2
            from psycopg2.extras import Json
            conn = _get_pg_conn()
            try:
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO single_commands (raw_command, bucket_type, extracted_json, is_valid)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                """, (raw_command, bucket_type, Json(extracted_json), is_valid))
                rid = cur.fetchone()[0]
                conn.commit()
                return rid
            finally:
                conn.close()
        except Exception as e:
            logger.warning(f"PostgreSQL save failed ({e}). Storing in SQLite fallback.")

    # Fallback / Default SQLite
    with _get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO single_commands (raw_command, bucket_type, extracted_json, is_valid)
            VALUES (?, ?, ?, ?)
        """, (raw_command, bucket_type, json_str, 1 if is_valid else 0))
        conn.commit()
        return cur.lastrowid

def save_opord_document(
    doc_name: str = "",
    raw_text: str = "",
    extracted_json: Optional[Dict[str, Any]] = None,
    is_valid: bool = True,
    doc_id: Optional[str] = None,
    filename: Optional[str] = None,
    json_data: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> int:
    """Saves OPORD document extraction to DB."""
    name = doc_name or doc_id or filename or "opord_doc"
    payload = extracted_json if extracted_json is not None else (json_data or {})
    json_str = json.dumps(payload, ensure_ascii=False)
    
    if DB_TYPE == "postgres":
        try:
            import psycopg2
            from psycopg2.extras import Json
            conn = _get_pg_conn()
            try:
                cur = conn.cursor()
                cur.execute("""
                    INSERT INTO opord_documents (doc_name, raw_text, extracted_json, is_valid)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id
                """, (name, raw_text, Json(payload), is_valid))
                rid = cur.fetchone()[0]
                conn.commit()
                return rid
            finally:
                conn.close()
        except Exception as e:
            logger.warning(f"PostgreSQL save failed ({e}). Storing in SQLite fallback.")

    with _get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO opord_documents (doc_name, raw_text, extracted_json, is_valid)
            VALUES (?, ?, ?, ?)
        """, (name, raw_text, json_str, 1 if is_valid else 0))
        conn.commit()
        return cur.lastrowid


def get_opord_document(doc_id_or_name: Any) -> Optional[Dict[str, Any]]:
    """Retrieves an OPORD document by ID or document name."""
    with _get_sqlite_conn() as conn:
        cur = conn.cursor()
        # Try finding by primary key ID first
        if str(doc_id_or_name).isdigit():
            cur.execute("""
                SELECT id, doc_name, raw_text, extracted_json, is_valid, created_at
                FROM opord_documents
                WHERE id = ?
                LIMIT 1
            """, (int(doc_id_or_name),))
            row = cur.fetchone()
            if row:
                try:
                    ext = json.loads(row["extracted_json"])
                except Exception:
                    ext = row["extracted_json"]
                return {
                    "id": row["id"],
                    "doc_name": row["doc_name"],
                    "raw_text": row["raw_text"],
                    "extracted_json": ext,
                    "is_valid": bool(row["is_valid"]),
                    "created_at": str(row["created_at"]),
                }

        # Otherwise look up by doc_name
        cur.execute("""
            SELECT id, doc_name, raw_text, extracted_json, is_valid, created_at
            FROM opord_documents
            WHERE doc_name = ?
            ORDER BY id DESC
            LIMIT 1
        """, (str(doc_id_or_name),))
        row = cur.fetchone()
        if row:
            try:
                ext = json.loads(row["extracted_json"])
            except Exception:
                ext = row["extracted_json"]
            return {
                "id": row["id"],
                "doc_name": row["doc_name"],
                "raw_text": row["raw_text"],
                "extracted_json": ext,
                "is_valid": bool(row["is_valid"]),
                "created_at": str(row["created_at"]),
            }
    return None


def get_all_opord_documents(limit: int = 50) -> List[Dict[str, Any]]:
    """Retrieves all parsed OPORD documents from persistence storage."""
    results = []
    with _get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, doc_name, raw_text, extracted_json, is_valid, created_at
            FROM opord_documents
            ORDER BY id DESC
            LIMIT ?
        """, (limit,))
        for row in cur.fetchall():
            try:
                ext = json.loads(row["extracted_json"])
            except Exception:
                ext = row["extracted_json"]
            results.append({
                "id": row["id"],
                "doc_name": row["doc_name"],
                "raw_text": row["raw_text"][:200] if row["raw_text"] else "",
                "extracted_json": ext,
                "is_valid": bool(row["is_valid"]),
                "created_at": str(row["created_at"]),
            })
    return results


def get_recent_commands(limit: int = 50) -> List[Dict[str, Any]]:
    """Fetches recent command parsing history from SQLite."""
    results = []
    with _get_sqlite_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, raw_command, bucket_type, extracted_json, is_valid, created_at
            FROM single_commands
            ORDER BY id DESC
            LIMIT ?
        """, (limit,))
        for row in cur.fetchall():
            try:
                extracted = json.loads(row["extracted_json"])
            except Exception:
                extracted = row["extracted_json"]
            results.append({
                "id": row["id"],
                "raw_command": row["raw_command"],
                "bucket_type": row["bucket_type"],
                "extracted_json": extracted,
                "is_valid": bool(row["is_valid"]),
                "created_at": str(row["created_at"])
            })
    return results

# Automatically initialize on module import
init_db()

