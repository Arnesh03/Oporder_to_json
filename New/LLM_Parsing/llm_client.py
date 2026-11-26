from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from pathlib import Path
from typing import List, Optional, Dict, Any, Union

from .config import (
    OLLAMA_HOST,
    OLLAMA_MODEL,
    LLM_TEMPERATURE,
    LLM_NUM_PREDICT,
    LLM_NUM_CTX,
    PARSING_DIR,
    REPO_ROOT,
)


def _post_json(
    url: str,
    payload: Dict[str, Any],
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 240,
) -> Dict[str, Any]:
    """Posts JSON payload to Ollama HTTP API with standard urllib."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="ignore")
        raise RuntimeError(
            f"HTTP {error.code} error from local Ollama ({url}):\n{body}"
        ) from error
    except urllib.error.URLError as error:
        raise RuntimeError(
            f"Could not connect to local Ollama at {url}. "
            f"Please ensure Ollama is running (`ollama serve`). Error: {error}"
        ) from error


def call_llm(
    prompt: Union[str, List[Dict[str, str]]],
    temperature: Optional[float] = None,
    format_json: bool = True,
    model: Optional[str] = None,
    **kwargs: Any,
) -> str:
    """
    Executes local Llama chat completion via local Ollama.
    100% offline, air-gapped; no external OpenAI calls.
    Accepts either a raw string prompt or a list of message dicts.
    """
    if isinstance(prompt, str):
        messages = [{"role": "user", "content": prompt}]
    elif isinstance(prompt, list):
        messages = prompt
    else:
        messages = [{"role": "user", "content": str(prompt)}]

    host = OLLAMA_HOST
    target_model = model or OLLAMA_MODEL
    url = f"{host}/api/chat"

    payload: Dict[str, Any] = {
        "model": target_model,
        "messages": messages,
        "stream": False,
        "options": {
            "temperature": temperature if temperature is not None else LLM_TEMPERATURE,
            "num_predict": LLM_NUM_PREDICT,
            "num_ctx": LLM_NUM_CTX,
        },
    }

    if format_json:
        payload["format"] = "json"

    # Debug prompt dump
    if os.getenv("PROMPT_DEBUG", "0").strip() == "1":
        dump_path = REPO_ROOT / "last_prompt_dump.txt"
        lines = [f"=== MODEL: {target_model} ==="]
        for m in messages:
            lines.append(f"--- {m.get('role', 'unknown').upper()} ---\n{m.get('content', '')}\n")
        try:
            dump_path.write_text("\n".join(lines), encoding="utf-8", errors="ignore")
        except Exception:
            pass

    res = _post_json(url, payload)
    return (res.get("message", {}) or {}).get("content", "") or ""


def generate_opord_json(
    opord_text: str,
    context_chunks: List[str],
    schema_text: str,
    doc_id: Optional[str] = None,
    source_path: Optional[str] = None,
) -> str:
    """Generates full OPORD JSON using local Llama."""
    ctx_block = "\n\n---\n\n".join([c for c in context_chunks if c.strip()])

    system_prompt = (
        "You are an expert military tactical operations planner. You convert operational orders (OPORDs) "
        "into strict, valid JSON conforming exactly to the provided doctrinal schema template.\n"
        "Output ONLY valid JSON. No markdown fences, no conversational prose, no extra commentary."
    )

    user_prompt = f"""
=== DOCTRINAL CONTEXT & LEXICON ===
{ctx_block}

=== SCHEMA TEMPLATE ===
{schema_text}

=== OPORD SOURCE TEXT ===
{opord_text}

Convert the OPORD source text into a single valid JSON object following the schema template.
"""

    messages = [
        {"role": "system", "content": system_prompt.strip()},
        {"role": "user", "content": user_prompt.strip()},
    ]

    return call_llm(messages, format_json=True)


def generate_single_command_json(
    command_text: str,
    schema_text: str,
    constraints_text: str = "",
) -> str:
    """Extracts entities from a single command into JSON according to the schema using local Llama."""
    system_prompt = (
        "You are a military command-to-JSON extractor. "
        "Return ONLY valid JSON. Do not include markdown fences or any other text. "
        "Strictly adhere to the provided schema and constraints."
    )
    user_parts = [
        f"SCHEMA:\n{schema_text}",
    ]
    if constraints_text:
        user_parts.append(f"CONSTRAINTS:\n{constraints_text}")
    user_parts.append(f"COMMAND:\n{command_text}")
    user_parts.append("Extract the information into JSON format.")

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]

    return call_llm(messages, format_json=True)


def llm_classify_command(command_text: str) -> str:
    """Classifies a tactical single command sentence into standard tactical buckets using local Llama."""
    system_prompt = (
        "You are a military tactical command classifier. "
        "Classify the tactical intent of the command sentence into exactly one of: "
        "Attack, Defend, Move, Capture, Breach, Firebase, Reconnaissance, Withdraw, Reserve.\n"
        "Respond with a JSON object: {\"command_bucket\": \"<Classification>\"}"
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Tactical Order: {command_text}"},
    ]

    try:
        raw = call_llm(messages, temperature=0.1, format_json=True)
        raw = call_llm(messages, temperature=0.0, format_json=True)
        parsed = json.loads(raw)
        bucket = parsed.get("command_bucket") or parsed.get("bucket")
        if bucket:
            return bucket.strip().capitalize()
    except Exception:
        pass

    # Keyword match fallback
    lower = command_text.lower()
    if "move" in lower or "induct" in lower:
        return "Move"
    if "capture" in lower or "seize" in lower:
        return "Capture"
    if "defend" in lower or "hold" in lower:
        return "Defend"
    if "breach" in lower:
        return "Breach"
    if "firebase" in lower or "fire support" in lower:
        return "Firebase"
    if "recon" in lower or "surveillance" in lower:
        return "Reconnaissance"
    if "withdraw" in lower or "retrograde" in lower:
        return "Withdraw"
    if "reserve" in lower:
        return "Reserve"
    return "Attack"

