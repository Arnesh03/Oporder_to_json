"""
LLM_SERVING.routes.routes_multiagent
------------------------------------
The serving contract the Wargaming UI consumes.

Four endpoints, all under ``/api/v1/opord``:

==========================  ==========================================================
``GET  /pipeline-status``   What this host can actually run, before anything is sent.
``POST /extract-text``      Decrypt and read an order; report the units found.
``POST /multiagent-parse``  Run the multi-agent pipeline over text or a server path.
``POST /unit-pipeline``     Same, from a multipart upload.
==========================  ==========================================================

Design note - no silent fallback.  The older ``/parse`` route answers 200 whatever
happens, so a caller cannot tell a multi-agent result from a degraded one with a
different schema shape.  These routes always name the pipeline that ran in
``pipeline``, and a failure is an error status with a stated cause.  Choosing a
degraded path is then the caller's decision, made knowingly, and the UI labels it
on screen.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..ingest import IngestError, order_text_from_bytes, order_text_from_path, survey_order
from ..task_sync import build_payload

logger = logging.getLogger("LLM-SERVING-MultiAgent-Router")

router = APIRouter(prefix="/api/v1/opord", tags=["OPORD Multi-Agent Pipeline"])

MAX_UPLOAD_BYTES = int(os.getenv("OPORD_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024)))


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class MultiAgentParseRequest(BaseModel):
    text: Optional[str] = Field(default=None, description="Raw OPORD document text")
    file_path: Optional[str] = Field(default=None, description="Path to a .docx/.txt order on the serving host")
    password: Optional[str] = Field(default=None, description="Password for a protected .docx")
    doc_id: Optional[str] = Field(default="opord_doc", description="Identifier for this document")
    plan_name: Optional[str] = Field(default=None, description="Plan name to show in the UI")
    model: Optional[str] = Field(default=None, description="Override the Ollama model for this run")
    max_workers: int = Field(default=4, ge=1, le=16, description="Turn-1 extraction concurrency")
    include_registry: bool = Field(default=True, description="Include the untouched registry dump")


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _ollama_status() -> Dict[str, Any]:
    """Is the local model server reachable, and what does it hold?"""
    from LLM_Parsing.config import OLLAMA_HOST, OLLAMA_MODEL

    status: Dict[str, Any] = {
        "host": OLLAMA_HOST,
        "model": os.getenv("OLLAMA_MODEL", OLLAMA_MODEL),
        "reachable": False,
        "models": [],
        "error": "",
    }
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=3) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        status["reachable"] = True
        status["models"] = [m.get("name") for m in body.get("models", []) if m.get("name")]
        status["model_present"] = any(
            (status["model"] or "").split(":")[0] == str(n).split(":")[0] for n in status["models"]
        )
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as exc:
        status["error"] = f"{type(exc).__name__}: {exc}"
    return status


def _run_pipeline(
    text: str,
    plan_name: Optional[str],
    model: Optional[str],
    max_workers: int,
    include_registry: bool,
) -> Dict[str, Any]:
    """
    Run the orchestrator over one order and shape the result for the UI.

    The orchestrator's progress callback is captured rather than printed, so the
    UI can show what each stage did instead of the operator having to read the
    server's terminal.
    """
    from LLM_Parsing.unit_pipeline import UnitOrchestrator

    progress: List[Dict[str, Any]] = []
    t0 = time.time()

    def capture(stage: str, data: Any = None) -> None:
        progress.append({"stage": stage, "at_ms": int((time.time() - t0) * 1000), "data": data})

    orchestrator = UnitOrchestrator(model_name=model, max_workers=max_workers)
    registry = orchestrator.run(text, callback=capture)
    elapsed_ms = int((time.time() - t0) * 1000)

    registry_dict = registry.to_dict()
    payload = build_payload(
        registry_dict,
        raw_text=text,
        plan_name=plan_name,
        pipeline="unit_pipeline",
        elapsed_ms=elapsed_ms,
    )
    payload["progress"] = progress
    if not include_registry:
        payload.pop("extracted", None)

    totals = payload["provenance"]["totals"]
    logger.info(
        "unit_pipeline run complete in %sms: %s agents, %s units, %s tasks, "
        "%s committed peer changes, %s gated",
        elapsed_ms,
        totals["agents"],
        totals["units"],
        totals["tasks"],
        totals["peerChangesCommitted"],
        totals["gatedRows"],
    )
    return payload


def _resolve_text(
    text: Optional[str],
    file_path: Optional[str],
    password: Optional[str],
) -> str:
    if file_path:
        try:
            resolved, _ = order_text_from_path(file_path, password)
        except IngestError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return resolved
    if text and text.strip():
        return text
    raise HTTPException(
        status_code=400,
        detail="Provide a non-empty 'text', or a 'file_path' to an order on the serving host.",
    )


async def _upload_bytes(file: UploadFile) -> bytes:
    blob = await file.read()
    if not blob:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(blob) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Order is {len(blob)} bytes; the limit is {MAX_UPLOAD_BYTES}.",
        )
    return blob


# ---------------------------------------------------------------------------
# GET /pipeline-status
# ---------------------------------------------------------------------------
@router.get("/pipeline-status")
def pipeline_status() -> Dict[str, Any]:
    """
    What this host can run right now.

    The UI calls this before offering the multi-agent option, so an operator is
    told that the model server is down rather than discovering it through a
    result that quietly came from somewhere else.
    """
    from LLM_Parsing.config import LLM_NUM_CTX, LLM_NUM_PREDICT, LLM_TEMPERATURE

    pipelines: Dict[str, Any] = {}

    try:
        from LLM_Parsing.unit_pipeline import UnitOrchestrator  # noqa: F401

        pipelines["unit_pipeline"] = {
            "available": True,
            "label": "Multi-agent unit pipeline",
            "detail": "Per-unit agents with a fixed-row registry, peer judging and an audit trail.",
        }
    except Exception as exc:
        pipelines["unit_pipeline"] = {
            "available": False,
            "label": "Multi-agent unit pipeline",
            "detail": f"Import failed: {type(exc).__name__}: {exc}",
        }

    try:
        from LLM_Parsing.multicall_pipeline import run_multicall_for_text  # noqa: F401

        pipelines["multicall"] = {
            "available": True,
            "label": "Multi-call staged pipeline",
            "detail": "Four sequential whole-document calls. Superseded; kept for comparison.",
        }
    except Exception as exc:
        pipelines["multicall"] = {
            "available": False,
            "label": "Multi-call staged pipeline",
            "detail": f"Import failed: {type(exc).__name__}: {exc}",
        }

    ollama = _ollama_status()
    ready = bool(pipelines["unit_pipeline"]["available"] and ollama["reachable"])

    return {
        "status": "SUCCESS",
        "ready": ready,
        "default_pipeline": "unit_pipeline",
        "pipelines": pipelines,
        "ollama": ollama,
        "model_settings": {
            "temperature": LLM_TEMPERATURE,
            "num_predict": LLM_NUM_PREDICT,
            "num_ctx": LLM_NUM_CTX,
            "timeout_s": 240,
        },
        "capabilities": {
            "decrypt_protected_docx": True,
            "task_sync_payload": True,
            "audit_trail": True,
            "agent_registry": True,
            "timing_agent": False,
        },
        "notes": [
            "This snapshot has no TimingAgent; start and end times are derived "
            "deterministically from each task's own DTG and are labelled with "
            "their source. No start time is invented to match a deadline.",
        ],
        "endpoints": [
            "GET  /api/v1/opord/pipeline-status",
            "POST /api/v1/opord/extract-text",
            "POST /api/v1/opord/multiagent-parse",
            "POST /api/v1/opord/unit-pipeline",
        ],
    }


# ---------------------------------------------------------------------------
# POST /extract-text
# ---------------------------------------------------------------------------
@router.post("/extract-text")
async def extract_text(
    file: UploadFile = File(...),
    password: Optional[str] = Form(default=None),
) -> Dict[str, Any]:
    """
    Decrypt and read an order, and report what the deterministic stages see.

    No model is called here.  The response carries the text, the issuing unit,
    the discovered units and which of them the pre-flight sieve would gate - so
    the operator can confirm the document was understood before paying for a run.
    """
    blob = await _upload_bytes(file)
    try:
        text, was_encrypted = order_text_from_bytes(blob, file.filename or "order.docx", password)
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail="The document was opened but contained no readable paragraphs.",
        )

    try:
        survey = survey_order(text)
    except Exception as exc:  # discovery must not cost the caller the text
        logger.warning("Unit survey failed: %s", exc)
        survey = {"issuing_unit": "", "units": [], "unit_detail": []}

    return {
        "status": "SUCCESS",
        "filename": file.filename,
        "was_encrypted": was_encrypted,
        "raw_text": text,
        **survey,
    }


# ---------------------------------------------------------------------------
# POST /multiagent-parse
# ---------------------------------------------------------------------------
@router.post("/multiagent-parse")
def multiagent_parse(payload: MultiAgentParseRequest) -> Dict[str, Any]:
    """Run the multi-agent pipeline over order text, or an order on this host."""
    text = _resolve_text(payload.text, payload.file_path, payload.password)
    try:
        result = _run_pipeline(
            text,
            payload.plan_name,
            payload.model,
            payload.max_workers,
            payload.include_registry,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("unit_pipeline failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=502,
            detail=(
                f"The multi-agent pipeline failed: {type(exc).__name__}: {exc}. "
                "Check that Ollama is running at the host reported by "
                "GET /api/v1/opord/pipeline-status."
            ),
        ) from exc
    result["doc_id"] = payload.doc_id
    return result


# ---------------------------------------------------------------------------
# POST /unit-pipeline
# ---------------------------------------------------------------------------
@router.post("/unit-pipeline")
async def unit_pipeline(
    file: UploadFile = File(...),
    password: Optional[str] = Form(default=None),
    doc_id: Optional[str] = Form(default=None),
    plan_name: Optional[str] = Form(default=None),
    model: Optional[str] = Form(default=None),
    max_workers: int = Form(default=4),
    include_registry: bool = Form(default=True),
) -> Dict[str, Any]:
    """Upload an order - protected or not - and run the multi-agent pipeline on it."""
    blob = await _upload_bytes(file)
    try:
        text, was_encrypted = order_text_from_bytes(blob, file.filename or "order.docx", password)
    except IngestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail="The document was opened but contained no readable paragraphs.",
        )

    try:
        result = _run_pipeline(
            text,
            plan_name or (file.filename or "").rsplit(".", 1)[0],
            model,
            max(1, min(16, max_workers)),
            include_registry,
        )
    except Exception as exc:
        logger.error("unit_pipeline failed for upload %s: %s", file.filename, exc, exc_info=True)
        raise HTTPException(
            status_code=502,
            detail=(
                f"The multi-agent pipeline failed: {type(exc).__name__}: {exc}. "
                "Check that Ollama is running at the host reported by "
                "GET /api/v1/opord/pipeline-status."
            ),
        ) from exc

    result["doc_id"] = doc_id or (file.filename or "order")
    result["filename"] = file.filename
    result["was_encrypted"] = was_encrypted
    result["raw_text"] = text
    return result
