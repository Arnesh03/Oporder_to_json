"""
LLM_SERVING.routes package

``routes_multiagent`` needs only FastAPI, so it is imported eagerly.  The other
routers reach for Redis, Celery, LangChain and Chroma at import time; they are
imported tolerantly so a host without those packages can still serve the
multi-agent lane the Wargaming UI uses.  A router that could not be imported is
bound to ``None`` and its reason recorded in ``IMPORT_ERRORS``.
"""

from __future__ import annotations

from typing import Dict

from .routes_multiagent import router as multiagent_router

IMPORT_ERRORS: Dict[str, str] = {}


def _try(name: str, module_path: str):
    try:
        return getattr(__import__(module_path, fromlist=["router"]), "router")
    except Exception as exc:
        IMPORT_ERRORS[name] = f"{type(exc).__name__}: {exc}"
        return None


health_router = _try("health_router", "LLM_SERVING.routes.routes_health")
commands_router = _try("commands_router", "LLM_SERVING.routes.routes_commands")
opord_router = _try("opord_router", "LLM_SERVING.routes.routes_opord")

__all__ = [
    "multiagent_router",
    "health_router",
    "commands_router",
    "opord_router",
    "IMPORT_ERRORS",
]
