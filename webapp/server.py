"""
Local test console for the OPORD -> JSON pipelines.

    uv run python webapp/server.py          # then open http://127.0.0.1:8000
    PORT=8080 uv run python webapp/server.py

Serves webapp/static/ plus a small JSON API around app/pipeline.py and
app/single_command_pipeline.py. Binds to 127.0.0.1 only; API keys stay in
.env and are never sent to the browser.
"""
from __future__ import annotations

import argparse
import base64
import binascii
import csv
import errno
import json
import os
import socket
import sqlite3
import sys
import tempfile
import logging
import threading
import uuid
import time
import traceback
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from app.config import ROOT_DIR  # noqa: E402  (also loads .env)
from app.llm_client import DEFAULT_MODELS, _get_available_buckets, _normalize_bucket, active_model_name  # noqa: E402
from app.schema_v2 import validate as validate_report  # noqa: E402
from app.pipeline import (  # noqa: E402
    DB_PATH,
    run_table_pipeline_for_text,
    run_table_pipeline_for_file,
    run_grounded_pipeline_for_file,
    run_grounded_pipeline_for_text,
)
from app import learned_hints  # noqa: E402
from app.single_command_pipeline import run_single_command_detailed  # noqa: E402
from scripts.eval_single_commands import DATASET, _read, summarize  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent / "static"
EXAMPLES_DIR = ROOT_DIR / "assets" / "examples"
SAMPLES_CSV = ROOT_DIR / "legacy" / "data" / "single_command.csv"
EVAL_RUNS_DIR = ROOT_DIR / "results" / "single_command_eval"
IMPROVE_DIR = ROOT_DIR / "results" / "auto_improve"
BACKENDS = ["gold", "ollama", "groq", "openrouter"]
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

# Pipelines read LLM settings from os.environ, so runs are serialized while a request's overrides apply
_RUN_LOCK = threading.Lock()


def _reload_env() -> None:
    """Re-read .env so edits (e.g. a newly pasted API key) apply without restarting the server."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    # The UI shows JSON and validation itself: keep the console quiet and never raise on invalid output
    os.environ["QUIET"] = "1"
    os.environ["PIPELINE_STRICT"] = "0"


_reload_env()


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@contextmanager
def _llm_settings(backend: str | None, model: str | None):
    """Apply the backend/model picked in the UI for one run, then restore the .env values."""
    backend = (backend or "").strip().lower()
    if backend and backend not in BACKENDS:
        raise ApiError(400, f"Unknown backend {backend!r}")
    _reload_env()
    keys = ["LLM_BACKEND"] + [f"{b.upper()}_MODEL" for b in DEFAULT_MODELS]
    saved = {k: os.environ.get(k) for k in keys}
    try:
        if backend:
            os.environ["LLM_BACKEND"] = backend
        if model and model.strip() and backend in DEFAULT_MODELS:
            os.environ[f"{backend.upper()}_MODEL"] = model.strip()
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _ollama_up() -> bool:
    url = urlparse(os.getenv("OLLAMA_HOST", "http://localhost:11434"))
    try:
        with socket.create_connection((url.hostname or "localhost", url.port or 11434), timeout=0.3):
            return True
    except OSError:
        return False


def _examples() -> list[dict]:
    dirs = sorted(p for p in EXAMPLES_DIR.iterdir() if (p / f"{p.name}.docx").exists())
    return [{"id": p.name, "has_gold": (p / f"{p.name}.json").exists()} for p in dirs]


def _single_db() -> str:
    return "postgres" if os.getenv("PG_HOST", "").strip() else "sqlite"


def _gold_metrics(doc_id: str, pred: Any) -> dict | None:
    """Score a v2 record against gold, table by table.

    Rows are aligned by content rather than by position and precision is reported, so a table
    cannot score well by emitting nothing, and a correct row found in a different place still
    counts. Unit names are compared across their surface forms: 'A_Coy' and 'A Company' are
    one unit.
    """
    name = Path(doc_id).name
    gold_path = EXAMPLES_DIR / name / f"{name}.json"
    if not gold_path.exists() or not isinstance(pred, dict):
        return None
    gold = json.loads(gold_path.read_text(encoding="utf-8"))
    try:
        from scripts.eval_tables import score as score_tables
        return score_tables(gold, pred)
    except Exception as e:  # malformed prediction
        return {"error": f"Could not score against gold: {e}"}


def _gold_provenance(doc_id: str) -> dict | None:
    """The hand-checked paragraph citations for an example, where one exists, so the console can
    show which of the record's citations agree with the gold's."""
    name = Path(doc_id).name
    path = EXAMPLES_DIR / name / f"{name}.provenance.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def _decode(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


# ── API handlers ──────────────────────────────────────────────

def api_status(_query: dict) -> dict:
    # Re-read .env so a freshly added key shows up on page reload; skip while a run is using os.environ
    if _RUN_LOCK.acquire(blocking=False):
        try:
            _reload_env()
        finally:
            _RUN_LOCK.release()
    return {
        "backend": os.getenv("LLM_BACKEND", "ollama").strip().lower(),
        "backends": BACKENDS,
        "models": {b: os.getenv(f"{b.upper()}_MODEL", "").strip() or m for b, m in DEFAULT_MODELS.items()},
        "keys": {
            "openrouter": bool(os.getenv("OPENROUTER_API_KEY", "").strip()),
            "groq": bool(os.getenv("GROQ_API_KEY", "").strip()),
        },
        "ollama_host": os.getenv("OLLAMA_HOST", "http://localhost:11434"),
        "ollama_up": _ollama_up(),
        "single_db": _single_db(),
        "buckets": _get_available_buckets(),
        "examples": _examples(),
    }


def api_samples(_query: dict) -> dict:
    samples, seen = [], set()
    with open(SAMPLES_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cmd = (row.get("Command") or "").strip()
            if cmd and cmd not in seen:  # the dataset has a few verbatim duplicates
                seen.add(cmd)
                samples.append({"command": cmd, "type": _normalize_bucket(row.get("Type") or "")})
    return {"samples": samples}


def api_single(body: dict) -> dict:
    text = (body.get("text") or "").strip()
    if not text:
        raise ApiError(400, "Enter a command first.")
    with _RUN_LOCK, _llm_settings(body.get("backend"), body.get("model")):
        t0 = time.time()
        result = run_single_command_detailed(text)
        result["model"] = active_model_name()
        result["elapsed_s"] = round(time.time() - t0, 2)
    return result


def _run_opord(body: dict) -> dict:
    source = body.get("source")
    # "staged" extracts the order in four passes and merges onto the full schema template, which
    # measured far better on unit/ORBAT structure for ~50% more time; "single" is one request for
    # the whole document. "hybrid" runs staged and then, only when the roster finds units staged
    # missed, the per-unit agents on top of it. All of them share the same validators, normaliser
    # and scoring downstream, so the four stay comparable.
    mode = (body.get("mode") or "tables").strip().lower()
    # v1 (single / staged / per-unit / hybrid) is retired: it produced the nested battalion
    # record, and the project now targets the ten-table DB-from-Op-Order schema.
    #
    # "tables" gives each of the ten passes the whole order. "grounded" segments the order into
    # paragraphs first, routes each to the tables its position can feed, and verifies every value
    # against the paragraph it came from — so it also returns the mapping from paragraph to cell.
    # Every strategy goes through app.strategies, so the console runs exactly what
    # scripts/compare_strategies_v2.py measures.
    from app.strategies import RUNNERS, run as run_strategy

    alias = {"tables": "whole"}
    strategy = alias.get(mode, mode)
    if strategy not in RUNNERS:
        raise ApiError(400, f"Unknown extraction strategy {mode!r}; "
                            f"one of {', '.join(sorted(RUNNERS) | {'tables'})}")
    mapping = None

    def convert(path_or_text: str, doc: str):
        rec, m = run_strategy(strategy, path_or_text, doc_id=doc)
        # Only the paragraph-anchored strategies produce a mapping worth rendering; the
        # whole-order passes see no paragraph boundaries, so there is nothing to show.
        return rec, (m if (m or {}).get("blocks") else None)
    with _RUN_LOCK, _llm_settings(body.get("backend"), body.get("model")), tempfile.TemporaryDirectory() as tmp:
        t0 = time.time()
        if source == "example":
            ex_id = Path(body.get("example_id") or "").name
            path = EXAMPLES_DIR / ex_id / f"{ex_id}.docx"
            if not ex_id or not path.exists():
                raise ApiError(400, f"Unknown example {ex_id!r}")
            doc_id = ex_id
            obj, mapping = convert(str(path), doc_id)
        elif source == "file":
            name = Path(body.get("filename") or "").name
            if Path(name).suffix.lower() not in (".docx", ".txt"):
                raise ApiError(400, "Upload a .docx or .txt file.")
            try:
                data = base64.b64decode(body.get("content_b64") or "", validate=True)
            except binascii.Error:
                raise ApiError(400, "File content is not valid base64.")
            path = Path(tmp) / name
            path.write_bytes(data)
            doc_id = path.stem
            obj, mapping = convert(str(path), doc_id)
        elif source == "text":
            text = (body.get("text") or "").strip()
            if not text:
                raise ApiError(400, "Paste OPORD text first.")
            doc_id = (body.get("doc_id") or "").strip() or "ui_text"
            if strategy in ("per_unit", "hybrid"):
                raise ApiError(400, f"The {mode} strategy needs an order with an outline to "
                                    "find units in. Upload the order, or pick an example.")
            if strategy == "grounded":
                obj, mapping = run_grounded_pipeline_for_text(text, doc_id=doc_id)
            else:
                obj = run_table_pipeline_for_text(text, doc_id=doc_id)
        else:
            raise ApiError(400, "source must be 'example', 'file' or 'text'.")
        model = active_model_name()
        elapsed = round(time.time() - t0, 2)

    ok, errors, warnings = validate_report(obj)
    return {
        "doc_id": doc_id,
        "model": model,
        "mode": mode,
        "json": obj,
        # Where every cell came from, and which paragraphs produced nothing. Only the grounded
        # strategy can answer that: the whole-order passes never see a paragraph boundary.
        "mapping": mapping,
        "gold_provenance": _gold_provenance(doc_id),
        "is_valid": ok,
        "errors": errors,
        "warnings": warnings,
        "gold_metrics": _gold_metrics(doc_id, obj),
        # The flat record is what gets validated and scored; this is the same facts regrouped
        # per unit so the result can actually be read.
        "elapsed_s": elapsed,
    }


# A full OPORD on the local model runs for several minutes. Holding an HTTP request open that
# long does not survive: browsers and proxies cut idle connections well before it finishes, so the
# server would complete the work, write the run to the database, and answer into a socket nobody
# was listening on any more. The conversion therefore runs on its own thread and the client polls.
_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()
_JOB_KEEP = 20


def _job_set(job_id: str, **fields) -> None:
    with _JOBS_LOCK:
        _JOBS.setdefault(job_id, {}).update(fields)


def api_opord(body: dict) -> dict:
    """Start a conversion and return its id straight away."""
    job_id = uuid.uuid4().hex[:12]
    _job_set(job_id, state="running", started=time.time(), result=None, error=None)

    def work() -> None:
        try:
            _job_set(job_id, state="done", result=_run_opord(body))
        except ApiError as e:
            _job_set(job_id, state="error", error=str(e), status=e.status)
        except Exception as e:  # a crash must end the job, not leave it polling for ever
            logging.getLogger("console").exception("OPORD job failed")
            _job_set(job_id, state="error", error=f"{type(e).__name__}: {e}", status=500)

    with _JOBS_LOCK:
        for stale in sorted(_JOBS, key=lambda k: _JOBS[k].get("started", 0))[:-_JOB_KEEP]:
            _JOBS.pop(stale, None)

    threading.Thread(target=work, name=f"opord-{job_id}", daemon=True).start()
    return {"job_id": job_id, "state": "running"}


def api_job(query: dict) -> dict:
    """Poll a conversion. Returns the finished payload once, then the job is forgotten."""
    job_id = (query.get("id") or [""])[0]
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            raise ApiError(404, "That conversion is no longer being tracked — it may have been "
                                "started before the server restarted. Run it again.")
        state = job.get("state")
        payload = {"state": state, "elapsed_s": round(time.time() - job.get("started", time.time()), 1)}
        if state == "done":
            payload["result"] = job["result"]
            _JOBS.pop(job_id, None)
        elif state == "error":
            payload["error"] = job.get("error")
            _JOBS.pop(job_id, None)
    return payload


def api_history(query: dict) -> dict:
    try:
        limit = max(1, min(int((query.get("limit") or ["30"])[0]), 200))
    except ValueError:
        limit = 30
    out = {"opord_runs": [], "single_commands": [], "single_db": _single_db()}
    if not DB_PATH.exists():
        return out

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "opord_runs" in tables:
            out["opord_runs"] = [dict(r) for r in conn.execute(
                "SELECT id, doc_id, model_name, is_valid, validation_errors, validation_warnings, json_output, created_at "
                "FROM opord_runs ORDER BY id DESC LIMIT ?", (limit,))]
        if "single_commands" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(single_commands)")}
            errors_col = "validation_errors" if "validation_errors" in cols else "NULL AS validation_errors"
            out["single_commands"] = [dict(r) for r in conn.execute(
                f"SELECT id, raw_command, bucket_type, extracted_json, is_valid, {errors_col}, created_at "
                "FROM single_commands ORDER BY id DESC LIMIT ?", (limit,))]
    finally:
        conn.close()

    for row in out["opord_runs"] + out["single_commands"]:
        for k in ("validation_errors", "validation_warnings", "json_output", "extracted_json"):
            if k in row:
                row[k] = _decode(row[k])

    # The unit view is derived, not stored, so a run opened from history has to have it rebuilt
    # here — otherwise past runs show raw JSON while a fresh conversion shows the readable view.
    for row in out["opord_runs"]:
        doc = row.get("json_output")
    return out


def _gold_by_id() -> dict:
    return {r["id"]: (r.get("gold") or {}) for r in _read(DATASET)}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except json.JSONDecodeError:
        return None


def api_evals(_query: dict) -> dict:
    """Every recorded evaluation run, newest first, scored with the current metric definition."""
    gold = _gold_by_id()
    runs = []
    for path in sorted(EVAL_RUNS_DIR.glob("*/results.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
        records = _read(path)
        if not records:
            continue
        s = summarize(records, gold)
        runs.append({
            "run": path.parent.name, "n": s["n"], "field_accuracy": s["field_accuracy"],
            "classification_accuracy": s["classification_accuracy"],
            "updated": datetime.fromtimestamp(path.stat().st_mtime).isoformat(sep=" ", timespec="minutes"),
        })
    return {"runs": runs}


def api_eval(query: dict) -> dict:
    """One evaluation run: the metrics plus the failures behind them."""
    name = Path((query.get("run") or [""])[0]).name
    path = EVAL_RUNS_DIR / name / "results.jsonl"
    if not name or not path.exists():
        raise ApiError(404, f"No evaluation run named {name!r}")

    gold = _gold_by_id()
    records = _read(path)
    mismatches = []
    for r in records:
        expected_fields = gold.get(r["id"]) or {}
        extracted = r["extracted"] if isinstance(r["extracted"], dict) else {}
        for field, ok in r["fields"].items():
            # A field the gold leaves empty is not part of accuracy, so it is not listed as a miss
            if not ok and expected_fields.get(field) is not None:
                mismatches.append({"id": r["id"], "field": f"{r['label']}.{field}", "command": r["command"],
                                   "expected": expected_fields.get(field), "got": extracted.get(field)})
    return {
        "run": name,
        "summary": summarize(records, gold),
        "misclassified": [{"id": r["id"], "label": r["label"], "pred": r["pred"], "command": r["command"]}
                          for r in records if not r["correct"]],
        "invalid": [{"id": r["id"], "pred": r["pred"], "errors": r["validation_errors"][:3]}
                    for r in records if not r["schema_valid"]],
        "mismatches": mismatches,
    }


def api_improve(_query: dict) -> dict:
    """Champion working memory and the accept/reject history of the self-improvement loop."""
    hints = learned_hints.load()
    state = _read_json(IMPROVE_DIR / "state.json") or {}
    splits = state.pop("splits", {}) or {}
    state["dev_size"], state["test_size"] = len(splits.get("dev") or []), len(splits.get("test") or [])
    return {
        "history": _read_json(IMPROVE_DIR / "history.json") or [],
        "state": state,
        "hints": {
            "version": hints.get("version", 0), "scores": hints.get("scores", {}), "enabled": learned_hints.enabled(),
            "classifier_examples": len(hints.get("classifier_examples") or []),
            "examples": {b: len(e) for b, e in (hints.get("extraction_examples") or {}).items()},
            "rules": {b: len(r) for b, r in (hints.get("field_rules") or {}).items()},
        },
    }


GET_ROUTES = {"/api/status": api_status, "/api/samples": api_samples, "/api/history": api_history,
              "/api/evals": api_evals, "/api/eval": api_eval, "/api/improve": api_improve, "/api/job": api_job}
POST_ROUTES = {"/api/single": api_single, "/api/opord": api_opord}


class Handler(BaseHTTPRequestHandler):
    server_version = "OpordTestConsole/1.0"

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in GET_ROUTES:
            return self._run(GET_ROUTES[url.path], parse_qs(url.query))
        self._static(url.path)

    def do_POST(self):
        url = urlparse(self.path)
        handler = POST_ROUTES.get(url.path)
        if handler is None:
            return self._send_json(404, {"error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self._send_json(400, {"error": "Request body must be JSON."})
        if not isinstance(body, dict):
            return self._send_json(400, {"error": "Request body must be a JSON object."})
        self._run(handler, body)

    def _run(self, handler, arg):
        try:
            self._send_json(200, handler(arg))
        except ApiError as e:
            self._send_json(e.status, {"error": str(e)})
        except Exception as e:  # pipeline failures (missing key, LLM down, unparseable output) go back to the UI
            traceback.print_exc()
            self._send_json(500, {"error": f"{type(e).__name__}: {e}"})

    def _send_json(self, status: int, payload: Any):
        self._send(status, json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _static(self, path: str):
        target = (STATIC_DIR / ("index.html" if path in ("", "/") else path.lstrip("/"))).resolve()
        if STATIC_DIR.resolve() not in target.parents or not target.is_file():
            return self._send_json(404, {"error": "Not found"})
        self._send(200, target.read_bytes(), CONTENT_TYPES.get(target.suffix, "application/octet-stream"))

    def _send(self, status: int, data: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        if args and "/api/" in str(args[0]):  # skip static-file noise
            super().log_message(fmt, *args)


def _port_taken(port: int) -> bool:
    """True if something already accepts connections on localhost:port (on macOS our bind could otherwise shadow it)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _bind(port: int, tries: int = 10) -> ThreadingHTTPServer:
    """Bind to `port`, or the next free one: 8000 is often taken by another dev server."""
    for candidate in range(port, port + tries):
        if not _port_taken(candidate):
            try:
                return ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            except OSError as e:
                if e.errno != errno.EADDRINUSE:
                    raise
        print(f"Port {candidate} is already in use, trying {candidate + 1}")
    raise SystemExit(f"No free port in {port}-{port + tries - 1}; pass --port <n>.")


def main() -> None:
    parser = argparse.ArgumentParser(description="OPORD -> JSON test console")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    server = _bind(parser.parse_args().port)
    port = server.server_address[1]
    print(f"OPORD -> JSON test console: http://127.0.0.1:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
