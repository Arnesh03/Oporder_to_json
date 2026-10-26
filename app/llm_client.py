from __future__ import annotations

import json
import os
import re
import csv
import urllib.error
import urllib.request
from pathlib import Path
from typing import List, Optional, Dict, Any
import time

from .config import ROOT_DIR
from .learned_hints import classifier_block, extraction_block
from .logger import get_logger
from .utils import extract_json

logger = get_logger("llm_client")

ASSETS_DIR = ROOT_DIR / "assets"
LEXICON_PATH = ASSETS_DIR / "lexicon" / "battalion_opord_lexicon_v1.json"
SCHEMA_REF_PATH = ASSETS_DIR / "rag_docs" / "schema_reference.md"
SINGLE_COMMANDS_SCHEMA_DIR = ASSETS_DIR / "schema" / "single_commands"
SINGLE_COMMAND_CSV_PATH = ROOT_DIR / "legacy" / "data" / "single_command.csv"

# Used when <BACKEND>_MODEL (OLLAMA_MODEL / GROQ_MODEL / OPENROUTER_MODEL) is not set
DEFAULT_MODELS = {
    "ollama": "llama3.2:3b",
    "groq": "llama-3.1-8b-instant",
    "openrouter": "nvidia/nemotron-3-super-120b-a12b:free",
}

# Groq and OpenRouter both provide OpenAI-compatible endpoints: backend -> (base_url, api key env var)
OPENAI_COMPAT_BACKENDS = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}

# Labelled CSV commands shown to the classifier per bucket
FEW_SHOT_PER_BUCKET = 2


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore").strip()


def _post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None,
               timeout: int = 600, retries: int = 2) -> Dict[str, Any]:
    """POST JSON. Rate limits and provider outages (429, 5xx) are retried briefly before giving up."""
    data = json.dumps(payload).encode("utf-8")
    delay = 5
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        if headers:
            for k, v in headers.items():
                req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.HTTPError as e:
            # Surface the provider's explanation (bad key, unknown model, rate limit), not a bare status code
            body = e.read().decode("utf-8", errors="ignore")[:500]
            if attempt < retries and (e.code == 429 or e.code >= 500):
                logger.warning("HTTP %s from provider; retrying in %ds", e.code, delay)
                time.sleep(delay)
                delay *= 2
                continue
            raise RuntimeError(f"HTTP {e.code} from {url}: {body}") from e


def _schema_summary(schema_text: str) -> str:
    """
    Small, cheap “required keys” helper so small models don’t need the full schema JSON.
    Not perfect, but good enough to prevent obvious missing keys.
    """
    try:
        s = json.loads(schema_text)
    except Exception:
        return ""

    top_req = s.get("required", [])
    props = s.get("properties", {}) if isinstance(s, dict) else {}

    def req_of(name: str) -> List[str]:
        node = props.get(name, {})
        if isinstance(node, dict):
            return node.get("required", []) or []
        return []

    parts = []
    if top_req:
        parts.append("TOP-LEVEL REQUIRED KEYS:\n- " + "\n- ".join(map(str, top_req)))

    # these are the big “must be correct” sections
    for k in ["metadata", "mission", "tasks", "grouping", "locations", "control_measures", "command_and_signal"]:
        r = req_of(k)
        if r:
            parts.append(f"\nREQUIRED keys inside `{k}`:\n- " + "\n- ".join(map(str, r)))

    return "\n".join(parts).strip()


def _build_prompt(opord_text: str, context_chunks: List[str], schema_text: str) -> List[Dict[str, str]]:
    lex = _read_text(LEXICON_PATH) if LEXICON_PATH.exists() else ""
    schema_ref = _read_text(SCHEMA_REF_PATH) if SCHEMA_REF_PATH.exists() else ""

    # For small models (ollama), default to schema_reference + summary, not full schema JSON
    use_full_schema = os.getenv("LLM_FULL_SCHEMA", "0").strip() == "1"
    schema_block = schema_text if use_full_schema else (schema_ref + "\n\n" + _schema_summary(schema_text))

    # Keep context bounded
    kmax = int(os.getenv("RAG_K_FOR_LLM", "6"))
    ctx = context_chunks[:kmax]
    ctx = [c[:2000] for c in ctx]  # hard cap per chunk
    ctx_block = "\n\n---\n\n".join(ctx)

    # The rules below are the failure modes measured against gold, not general advice: the model
    # reliably stamped every unit with the order's own echelon, left parent_id blank, omitted the
    # issuing battalion from its own grouping, and emitted relation records with every field empty.
    system = (
        "You are an OPORD-to-JSON converter.\n"
        "Return ONLY valid JSON (no markdown, no commentary).\n"
        "Do not invent extra keys. Do not omit required keys.\n"
        "Use lexicon values where applicable.\n"
        "\n"
        "Units and grouping:\n"
        "- List the issuing unit itself (the unit named in mission.unit) in grouping.units, "
        "alongside its subordinates.\n"
        "- echelon is the level of THAT unit, not the level of the order: a company is "
        "'company' even in a battalion order.\n"
        "- Set parent_id on each subordinate to the unit_id it belongs to.\n"
        "- Only include units the order actually names. Do not add a unit to round out a structure.\n"
        "- Record command relationships in grouping.relations (organic, attached, opcon, "
        "in_support_of). Omit a relation entirely rather than emitting one with empty fields.\n"
        "- Every unit_id, loc_id, cm_id or phase_id you reference must be defined elsewhere in "
        "the same record. Leave a reference out rather than pointing at something undefined.\n"
        "\n"
        "Section names:\n"
        "- Use the schema's exact key names, never the doctrinal heading: logistics goes in "
        "'sustainment' (not administration_and_logistics), communications in 'command_and_signal' "
        "(not command_and_electronics).\n"
        "- Inside a section, use only the field names the schema shows for it.\n"
        "- If the order genuinely says nothing about a section, leave it out rather than "
        "inventing fields for it. A missing section is a smaller problem than a wrong one.\n"
        "- task_verb must be an action from the lexicon. Conditions like 'be prepared' or "
        "'on order' are not verbs: put the real action in task_verb and set conditions.be_prepared "
        "or conditions.on_order instead.\n"
    )

    user = (
        "SCHEMA / RULES:\n"
        f"{schema_block}\n\n"
        "LEXICON:\n"
        f"{lex}\n\n"
        "RAG CONTEXT:\n"
        f"{ctx_block}\n\n"
        "OPORD TEXT:\n"
        f"{opord_text}\n\n"
        "TASK:\n"
        "Convert the OPORD into a JSON that strictly matches the schema.\n"
        "Output JSON only."
    )

    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _gold_mode(doc_id: Optional[str], source_path: Optional[str]) -> str:
    ex_id = (doc_id or "").strip()
    if not ex_id and source_path:
        ex_id = Path(source_path).stem
    if not ex_id:
        raise ValueError("gold mode needs doc_id or source_path to infer example id")

    gold = ASSETS_DIR / "examples" / ex_id / f"{ex_id}.json"
    if gold.exists():
        logger.debug("Reading gold JSON from %s", gold)
        return _read_text(gold)

    logger.error("Gold JSON not found: %s", gold)
    raise FileNotFoundError(f"Gold JSON not found: {gold}")


def _backend() -> str:
    return os.getenv("LLM_BACKEND", "ollama").strip().lower()


def active_model_name() -> str:
    """Model the active backend uses (recorded with each run); for 'gold' this is just 'gold'."""
    backend = _backend()
    if backend in DEFAULT_MODELS:
        return os.getenv(f"{backend.upper()}_MODEL", "").strip() or DEFAULT_MODELS[backend]
    return backend


def _ollama_mode(model: str, messages: List[Dict[str, str]], schema: Optional[Dict[str, Any]] = None) -> str:
    host = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    url = host + "/api/chat"

    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        # Ollama constrains the reply to a JSON schema when given one; "json" is the loose fallback
        "format": schema or "json",
        # Reasoning models (qwen3) otherwise spend minutes on a <think> block before the JSON:
        # on an M1, one extraction went from 5m55s to 17s with thinking off. OLLAMA_THINK=1 re-enables it.
        "think": os.getenv("OLLAMA_THINK", "0").strip() == "1",
        "options": {
            "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
            # The full-OPORD prompt (schema + lexicon + RAG context + order) runs ~4.5k tokens,
            # so 4096 silently truncates it; 8192 leaves headroom for learned hints too.
            "num_ctx": int(os.getenv("OLLAMA_NUM_CTX", "8192")),
        },
    }
    t0 = time.time()
    try:
        out = _post_json(url, payload)
    except RuntimeError as e:
        if "think" not in str(e).lower():
            raise
        payload.pop("think")  # this model or Ollama build doesn't take the flag
        out = _post_json(url, payload)
    dur = time.time() - t0
    resp_text = (out.get("message", {}) or {}).get("content", "") or ""
    logger.debug("Ollama API call took %.2fs. Received %d chars.", dur, len(resp_text))
    return resp_text


def _openai_compat_mode(base_url: str, api_key: str, model: str, messages: List[Dict[str, str]]) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"}
    payload = {
        "model": model,
        "messages": messages,
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.2")),
        "response_format": {"type": "json_object"},
    }
    t0 = time.time()
    out = _post_json(url, payload, headers=headers)
    dur = time.time() - t0
    if not out.get("choices"):
        # OpenRouter reports some failures (rate limits, upstream provider errors) inside a 200 response
        err = out.get("error") if isinstance(out.get("error"), dict) else {"message": str(out)[:300]}
        raise RuntimeError(f"HTTP {err.get('code', 200)} from {url}: {err.get('message')}")
    resp_text = out["choices"][0]["message"].get("content") or ""
    logger.debug("OpenAI API call took %.2fs. Received %d chars.", dur, len(resp_text))
    return resp_text


def _chat(messages: List[Dict[str, str]], schema: Optional[Dict[str, Any]] = None) -> str:
    """
    Send chat messages to the LLM_BACKEND provider and return the raw reply text.
    `schema` is a JSON schema the reply must follow; only Ollama enforces it per request.
    """
    backend = _backend()
    if backend == "ollama":
        return _ollama_mode(active_model_name(), messages, schema)

    if backend in OPENAI_COMPAT_BACKENDS:
        base_url, key_var = OPENAI_COMPAT_BACKENDS[backend]
        key = os.getenv(key_var, "").strip()
        if not key:
            raise RuntimeError(f"{key_var} missing (set it in .env)")
        return _openai_compat_mode(base_url, key, active_model_name(), messages)

    raise ValueError(f"Unknown LLM_BACKEND={backend!r} for LLM calls (use ollama, groq or openrouter)")


def generate_opord_json(
    opord_text: str,
    context_chunks: List[str],
    schema_text: str,
    doc_id: Optional[str] = None,
    source_path: Optional[str] = None,
) -> str:
    backend = _backend()
    logger.info("Using LLM_BACKEND: %s", backend)

    if backend == "gold":
        logger.info("Gold mode selected. Bypassing prompt generation and returning ground-truth JSON.")
        return _gold_mode(doc_id, source_path)

    return _chat(_build_prompt(opord_text, context_chunks, schema_text))


def _normalize_bucket(label: str) -> str:
    """'Capture' -> 'CAPTURE', 'additional set' / 'additional_set' -> 'ADDITIONAL-SET'."""
    return re.sub(r"[\s_]+", "-", label.strip().upper())


def _get_available_buckets() -> List[str]:
    """Buckets come from assets/schema/single_commands/<bucket>_schema.json (additional_set -> ADDITIONAL-SET)."""
    buckets = sorted(
        _normalize_bucket(f.stem.replace("_schema", ""))
        for f in SINGLE_COMMANDS_SCHEMA_DIR.glob("*_schema.json")
    )
    return buckets or ["MOVE", "NON-MOVE"]


def _get_few_shot_examples(buckets: List[str]) -> str:
    """Up to FEW_SHOT_PER_BUCKET labelled commands from the single-command CSV for every bucket."""
    if not SINGLE_COMMAND_CSV_PATH.exists():
        return ""

    examples = []
    counts = {b: 0 for b in buckets}

    try:
        with open(SINGLE_COMMAND_CSV_PATH, "r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                cmd = (row.get("Command") or "").strip()
                t = _normalize_bucket(row.get("Type") or "")
                if cmd and t in counts and counts[t] < FEW_SHOT_PER_BUCKET:
                    examples.append(f"Command: '{cmd}'\nClassification: {{\"bucket\": \"{t}\"}}")
                    counts[t] += 1
                if all(c >= FEW_SHOT_PER_BUCKET for c in counts.values()):
                    break
    except Exception as e:
        logger.warning("Failed to read CSV for few-shot examples: %s", e)
        return ""

    if examples:
        return "EXAMPLES:\n" + "\n\n".join(examples) + "\n\n"
    return ""


def llm_classify_command(command_text: str, fallback: bool = True) -> str:
    """
    Classifies a single command into one of the available buckets (e.g. MOVE, CAPTURE, ADDITIONAL-SET).
    Falls back to MOVE if the reply has no usable bucket, or if the LLM call fails
    (with fallback=False call failures such as rate limits raise instead, so evaluations don't count them as MOVE).
    """
    buckets = _get_available_buckets()

    system = (
        f"You are a military command classifier. Classify the command into one of the following buckets: {', '.join(buckets)}.\n\n"
        f"{_get_few_shot_examples(buckets)}"
        f"{classifier_block(buckets)}"
        "Return ONLY a JSON object with a single key 'bucket'."
    )
    user = f"COMMAND:\n{command_text}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    bucket_schema = {
        "type": "object",
        "properties": {"bucket": {"type": "string", "enum": buckets}},
        "required": ["bucket"],
    }
    try:
        reply = _chat(messages, bucket_schema)
    except Exception as e:
        if not fallback:
            raise
        logger.warning("Classification error (%s); falling back to MOVE", e)
        return "MOVE"

    try:
        bucket = _normalize_bucket(str(extract_json(reply).get("bucket") or ""))
    except Exception as e:
        logger.warning("Unparseable classifier reply (%s); falling back to MOVE", e)
        return "MOVE"

    if not bucket:
        logger.warning("Classifier returned no bucket; falling back to MOVE")
        return "MOVE"
    if bucket not in buckets:
        logger.warning("Classifier returned unknown bucket %r (known: %s); using the fallback schema", bucket, ", ".join(buckets))
    return bucket


def generate_single_command_json(command_text: str, schema_text: str, constraints_text: str = "", bucket: str = "") -> str:
    """
    Extracts entities from a single command into JSON according to the schema.
    `bucket` adds that bucket's learned rules and corrected examples to the prompt.
    """
    system = (
        "You are a command-to-JSON extractor. "
        "Return ONLY valid JSON. Do not include markdown fences or any other text. "
        "Strictly adhere to the provided schema and constraints."
    )
    user_parts = [
        f"SCHEMA:\n{schema_text}",
    ]
    if constraints_text:
        user_parts.append(f"CONSTRAINTS:\n{constraints_text}")
    learned = extraction_block(bucket) if bucket else ""
    if learned:
        user_parts.append(learned)
    user_parts.append(f"COMMAND:\n{command_text}")
    user_parts.append("Extract the information into JSON format.")

    user = "\n\n".join(user_parts)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    try:
        schema = json.loads(schema_text)
    except json.JSONDecodeError:
        schema = None
    return _chat(messages, schema)
