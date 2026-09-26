"""
Working memory for the single-command lane: corrected examples and rules learned from evaluation
failures (or from a reviewer's corrections). scripts/auto_improve.py writes this file; the prompts
in llm_client.py read it, so an accepted improvement applies to the next run without retraining.

Set LEARNED_HINTS=0 to ignore the file (used to measure a baseline).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any

from .config import ROOT_DIR
from .logger import get_logger

logger = get_logger("learned_hints")

HINTS_PATH = ROOT_DIR / "assets" / "eval" / "learned_hints.json"
MAX_EXAMPLES_PER_BUCKET = 3
EMPTY: dict[str, Any] = {
    "version": 0,          # bumped on every accepted update
    "updated": None,
    "scores": {},          # accuracy that got this version accepted
    "classifier_examples": [],   # [{"command": ..., "bucket": ...}]
    "extraction_examples": {},   # bucket -> [{"command": ..., "expected": {...}}]
    "field_rules": {},           # bucket -> ["short rule", ...]
}


def enabled() -> bool:
    return os.getenv("LEARNED_HINTS", "1").strip() != "0"


def load() -> dict:
    """Current working memory, or an empty one when the file is missing, unreadable or disabled."""
    if not enabled() or not HINTS_PATH.exists():
        return dict(EMPTY)
    try:
        return {**EMPTY, **json.loads(HINTS_PATH.read_text(encoding="utf-8"))}
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Ignoring unreadable %s (%s)", HINTS_PATH.name, e)
        return dict(EMPTY)


def save(hints: dict) -> dict:
    """Write a new version of the working memory and return what was written."""
    out = {
        **EMPTY, **hints,
        "version": int(hints.get("version", 0)) + 1,
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    HINTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    HINTS_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Learned hints v%d saved to %s", out["version"], HINTS_PATH.name)
    return out


def classifier_block(buckets: list[str]) -> str:
    """Corrected labelled commands appended to the classifier prompt."""
    rows = [e for e in load().get("classifier_examples", []) if e.get("command") and e.get("bucket") in buckets]
    if not rows:
        return ""
    body = "\n\n".join(f"Command: '{e['command']}'\nClassification: {{\"bucket\": \"{e['bucket']}\"}}" for e in rows)
    return f"CORRECTED EXAMPLES:\n{body}\n\n"


def extraction_block(bucket: str) -> str:
    """Rules and worked examples for one bucket, appended to the extraction prompt."""
    hints = load()
    parts = []
    rules = hints.get("field_rules", {}).get(bucket) or []
    if rules:
        parts.append("LEARNED RULES (from corrected output):\n- " + "\n- ".join(rules))
    for example in (hints.get("extraction_examples", {}).get(bucket) or [])[:MAX_EXAMPLES_PER_BUCKET]:
        parts.append("LEARNED EXAMPLE:\nCOMMAND:\n" + example["command"]
                     + "\nCORRECT JSON:\n" + json.dumps(example["expected"], ensure_ascii=False))
    return "\n\n".join(parts)
