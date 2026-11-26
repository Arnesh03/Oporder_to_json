"""
LLM_SERVING.multiagent_server
-----------------------------
The serving process the Wargaming UI talks to.

``LLM_SERVING.server`` mounts every lane, which means it needs Redis, Celery,
LangChain and Chroma before it will start.  The UI needs none of that: it needs
the multi-agent pipeline, a local Ollama, and python-docx to open the order.
This app mounts only that, so the integration runs on an air-gapped host with a
short dependency list - and the single claim the deck makes about the call path
(urllib against loopback, nothing else) stays checkable.

Run it::

    python -m LLM_SERVING.multiagent_server            # :8002
    TTCI_PORT=8010 python -m LLM_SERVING.multiagent_server

The older lanes are mounted too when their dependencies happen to be present;
when they are not, their absence is reported at ``/`` rather than fatal.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

SERVING_DIR = Path(__file__).resolve().parent
REPO_ROOT = SERVING_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from LLM_SERVING.config import TTCI_HOST, TTCI_PORT  # noqa: E402
from LLM_SERVING.routes.routes_multiagent import router as multiagent_router  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
logger = logging.getLogger("LLM-SERVING-MultiAgent")

app = FastAPI(
    title="OPORD Multi-Agent Unit Pipeline",
    version="1.0.0",
    description=(
        "Offline multi-agent extraction of operational orders into canonical "
        "tasking JSON, with the per-agent provenance the Wargaming UI displays."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
)

# The UI is served by Vite in development and from a static bundle in
# production; both are a different origin from this service.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# The multi-agent router is mounted first so that its concrete paths
# (/pipeline-status, /extract-text, ...) are matched before the older router's
# catch-all GET /api/v1/opord/{doc_id}.
app.include_router(multiagent_router)

OPTIONAL_LANES: Dict[str, str] = {}

for module_path, attr, label in (
    ("LLM_SERVING.routes.routes_health", "router", "health"),
    ("LLM_SERVING.routes.routes_commands", "router", "commands"),
    ("LLM_SERVING.routes.routes_opord", "router", "opord-multicall"),
):
    try:
        module = __import__(module_path, fromlist=[attr])
        app.include_router(getattr(module, attr))
        OPTIONAL_LANES[label] = "mounted"
    except Exception as exc:
        OPTIONAL_LANES[label] = f"not mounted - {type(exc).__name__}: {exc}"
        logger.info("Optional lane %r not mounted: %s", label, exc)


@app.get("/", tags=["Service"])
def service_root() -> Dict[str, Any]:
    """What this process is, and which lanes came up."""
    return {
        "service": "OPORD Multi-Agent Unit Pipeline",
        "primary_lane": "mounted",
        "optional_lanes": OPTIONAL_LANES,
        "ui_contract": "GET /api/v1/opord/pipeline-status",
        "docs": "/docs",
    }


@app.exception_handler(Exception)
async def unhandled(request, exc: Exception) -> JSONResponse:
    """
    Never answer 200 with a degraded body.

    An unexpected failure is reported as one, with its type, so a caller can
    tell a real result from a fallback instead of having to infer it from the
    shape of the JSON.
    """
    logger.error("Unhandled error on %s: %s", request.url.path, exc, exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "status": "ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "path": str(request.url.path),
        },
    )


def main() -> None:
    import uvicorn

    logger.info("Serving the multi-agent OPORD pipeline on %s:%s", TTCI_HOST, TTCI_PORT)
    logger.info("UI status endpoint: http://127.0.0.1:%s/api/v1/opord/pipeline-status", TTCI_PORT)
    uvicorn.run(app, host=TTCI_HOST, port=TTCI_PORT, log_level="info")


if __name__ == "__main__":
    main()
