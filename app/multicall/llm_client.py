"""LLM seam for the vendored staged pipeline.

The staged modules call `call_llm(prompt, ...)`. Routing that through this project's own client
rather than their original one means the stages inherit the backend and model chosen in .env or
the console, the context size we measured, reasoning mode off, and the retry/timeout behaviour —
their client hardcoded llama3.2 and used a socket timeout short enough that a long order timed
out mid-generation.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional, Union

from ..llm_client import _chat
from ..logger import get_logger

logger = get_logger("multicall.llm")


def call_llm(
    prompt: Union[str, List[Dict[str, str]]],
    temperature: Optional[float] = None,
    format_json: bool = True,
    model: Optional[str] = None,
    **kwargs: Any,
) -> str:
    """Run one stage prompt. Signature matches the vendored modules' expectations."""
    if isinstance(prompt, str):
        messages = [{"role": "user", "content": prompt}]
    elif isinstance(prompt, list):
        messages = prompt
    else:
        messages = [{"role": "user", "content": str(prompt)}]

    # Each stage asks for one section rather than the whole order, so a stage that wants strict
    # JSON gets the loose json mode: the per-stage shapes differ from the full-document schema,
    # and constraining to the wrong one would be worse than not constraining at all.
    previous_temp = os.environ.get("LLM_TEMPERATURE")
    previous_model = os.environ.get("OLLAMA_MODEL")
    try:
        if temperature is not None:
            os.environ["LLM_TEMPERATURE"] = str(temperature)
        if model:
            os.environ["OLLAMA_MODEL"] = model
        return _chat(messages, schema={"type": "object"} if format_json else None)
    finally:
        for key, value in (("LLM_TEMPERATURE", previous_temp), ("OLLAMA_MODEL", previous_model)):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


__all__ = ["call_llm"]
