import sqlite3
from pathlib import Path
from datetime import datetime
import json

from .config import DB_PATH

def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS opord_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id TEXT,
                echelon TEXT,
                raw_text TEXT,
                json TEXT,
                created_at TEXT
            );
            """
        )
        conn.commit()
    finally:
        conn.close()

def save_opord_json(doc_id: str, echelon: str, raw_text: str, json_data: dict) -> None:
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO opord_documents (doc_id, echelon, raw_text, json, created_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (
                doc_id,
                echelon,
                raw_text,
                json.dumps(json_data, ensure_ascii=False),
                datetime.utcnow().isoformat()
            )
        )
        conn.commit()
    finally:
        conn.close()
