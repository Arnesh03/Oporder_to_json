from pathlib import Path
from typing import Any
import json

def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")

def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")

def pretty_print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def repair_truncated_json(s: str) -> str:
    """Attempts to repair truncated JSON by closing unclosed strings, arrays, and objects."""
    s = s.strip()
    if not s:
        return "{}"

    in_string = False
    escape = False
    stack = []
    for ch in s:
        if escape:
            escape = False
            continue
        if ch == "\\":
            if in_string:
                escape = True
            continue
        if ch == '"':
            in_string = not in_string
            continue
        if not in_string:
            if ch in ("{", "["):
                stack.append(ch)
            elif ch == "}" and stack and stack[-1] == "{":
                stack.pop()
            elif ch == "]" and stack and stack[-1] == "[":
                stack.pop()

    # If string was left open, close it
    if in_string:
        s += '"'

    import re
    # Remove trailing comma or fix dangling colon
    s = re.sub(r",\s*$", "", s)
    s = re.sub(r":\s*$", ": null", s)

    # Close remaining brackets in reverse order
    for open_ch in reversed(stack):
        if open_ch == "{":
            s += "}"
        elif open_ch == "[":
            s += "]"

    return s


def parse_llm_json(raw: str) -> Any:
    """
    Resilient parser for LLM-generated JSON:
    1. Strips markdown fences (```json ... ```).
    2. Slices from the first opening brace `{` or bracket `[`.
    3. Handles literal newlines and control characters using strict=False.
    4. Automatically cleans trailing commas.
    5. Recovers from truncated outputs via repair_truncated_json.
    6. Unwraps single-element lists if an object is expected.
    """
    import re
    if not raw or not raw.strip():
        return {}

    s = raw.strip()

    # Step 1: Strip markdown code fences if wrapped
    if "```" in s:
        m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", s)
        if m:
            s = m.group(1).strip()

    # Step 2: Locate first '{' or '['
    first_brace = s.find("{")
    first_bracket = s.find("[")
    start_idx = -1
    if first_brace != -1 and (first_bracket == -1 or first_brace < first_bracket):
        start_idx = first_brace
    elif first_bracket != -1:
        start_idx = first_bracket

    if start_idx != -1:
        s = s[start_idx:]

    # Attempt 1: Direct parse with strict=False (allows unescaped control chars/newlines)
    try:
        obj = json.loads(s, strict=False)
        if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
            return obj[0]
        return obj
    except Exception:
        pass

    # Attempt 2: Slice to last closing brace/bracket if present and clean trailing commas
    last_brace = s.rfind("}")
    last_bracket = s.rfind("]")
    end_idx = max(last_brace, last_bracket)
    if end_idx != -1:
        candidate = s[: end_idx + 1]
        try:
            obj = json.loads(candidate, strict=False)
            if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
                return obj[0]
            return obj
        except Exception:
            cleaned = re.sub(r",\s*([\]}])", r"\1", candidate)
            try:
                obj = json.loads(cleaned, strict=False)
                if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
                    return obj[0]
                return obj
            except Exception:
                pass

    # Attempt 3: Truncation recovery
    cleaned = re.sub(r",\s*([\]}])", r"\1", s)
    repaired = repair_truncated_json(cleaned)
    try:
        obj = json.loads(repaired, strict=False)
        if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
            return obj[0]
        return obj
    except Exception:
        pass

    # Attempt 4: Trailing comma cleanup on repaired
    repaired_cleaned = re.sub(r",\s*([\]}])", r"\1", repaired)
    try:
        obj = json.loads(repaired_cleaned, strict=False)
        if isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict):
            return obj[0]
        return obj
    except Exception as e:
        raise ValueError(
            f"Failed to parse LLM JSON after all resilience fallbacks: {e}. "
            f"Raw output preview: {raw[:300]}"
        ) from e

