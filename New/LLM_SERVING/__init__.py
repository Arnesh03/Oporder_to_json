"""
LLM_SERVING Package
-------------------
Modular Serving Layer for TTCI (Text-to-Command Interpretation) and OPORD processing.
Separates network APIs, Celery workers, and request validation from the core LLM_Parsing engine.

Import policy
-------------
The multi-agent lane (``task_sync``, ``routes_multiagent``, ``multiagent_server``)
must stay importable on an air-gapped host that has only FastAPI and python-docx
installed.  The older lanes pull in Redis, Celery, LangChain and Chroma, so the
imports below are tolerant: a missing optional dependency leaves that name bound
to ``None`` and records why in ``UNAVAILABLE`` instead of breaking the package.
Check ``UNAVAILABLE`` when a name you expected is ``None``.
"""

from __future__ import annotations

from typing import Dict

#: Names that could not be imported, mapped to the reason.
UNAVAILABLE: Dict[str, str] = {}


def _optional(name: str, loader):
    """Bind an optional import, recording the failure instead of raising."""
    try:
        return loader()
    except Exception as exc:  # ImportError, and anything a module does at import
        UNAVAILABLE[name] = f"{type(exc).__name__}: {exc}"
        return None


# --- always available: pure-stdlib / pydantic-only modules -----------------
from .schemas import (  # noqa: E402
    CommandParseRequest,
    CommandSubmitResponse,
    JobStatusResponse,
    ClassifyRequest,
    ClassifyResponse,
    OpordParseRequest,
    OpordParseResponse,
    TaskSyncRow,
    BatchCommandsRequest,
    BatchCommandsResponse,
)
from .task_sync import (  # noqa: E402
    build_payload,
    build_task_sync,
    build_meta_data,
    parse_dtg,
    PHASE_PALETTE,
)

# --- the multi-agent lane: needs FastAPI, nothing heavier ------------------
multiagent_router = _optional(
    "multiagent_router",
    lambda: __import__(
        "LLM_SERVING.routes.routes_multiagent", fromlist=["router"]
    ).router,
)

# --- the older lanes: need Redis / Celery / LangChain / Chroma -------------
LLMServingService = _optional(
    "LLMServingService",
    lambda: __import__("LLM_SERVING.service", fromlist=["LLMServingService"]).LLMServingService,
)
health_router = _optional(
    "health_router",
    lambda: __import__("LLM_SERVING.routes.routes_health", fromlist=["router"]).router,
)
commands_router = _optional(
    "commands_router",
    lambda: __import__("LLM_SERVING.routes.routes_commands", fromlist=["router"]).router,
)
opord_router = _optional(
    "opord_router",
    lambda: __import__("LLM_SERVING.routes.routes_opord", fromlist=["router"]).router,
)
app = _optional("app", lambda: __import__("LLM_SERVING.server", fromlist=["app"]).app)

__all__ = [
    "app",
    "UNAVAILABLE",
    "LLMServingService",
    "CommandParseRequest",
    "CommandSubmitResponse",
    "JobStatusResponse",
    "ClassifyRequest",
    "ClassifyResponse",
    "OpordParseRequest",
    "OpordParseResponse",
    "TaskSyncRow",
    "BatchCommandsRequest",
    "BatchCommandsResponse",
    "health_router",
    "commands_router",
    "opord_router",
    "multiagent_router",
    "build_payload",
    "build_task_sync",
    "build_meta_data",
    "parse_dtg",
    "PHASE_PALETTE",
]
