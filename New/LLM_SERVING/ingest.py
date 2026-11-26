"""
LLM_SERVING.ingest
------------------
Document intake for the multi-agent lane: turn an uploaded or on-disk operational
order into plain text, decrypting it first when it is password-protected.

Nothing is written to disk except the short-lived temporary file the decryptor
needs to read (agile ECMA-376 decryption works from a path), and that file is
removed in a ``finally`` block.  Decrypted plaintext never reaches the disk.
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("LLM-SERVING-Ingest")

TEXT_SUFFIXES = {".txt", ".text", ".md"}


class IngestError(RuntimeError):
    """Raised when a document cannot be read - always with an actionable message."""


def _docx_to_text(blob: bytes) -> str:
    import docx  # imported here so the module stays importable without python-docx

    doc = docx.Document(io.BytesIO(blob))
    return "\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())


def _decrypt(blob: bytes, password: str, suffix: str = ".docx") -> bytes:
    from LLM_Parsing.unit_pipeline.decrypt_docx import decrypt_agile_docx

    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(blob)
            tmp_path = tmp.name
        return decrypt_agile_docx(tmp_path, password)
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _convert_legacy_doc(blob: bytes) -> Optional[bytes]:
    """
    Convert a Word 97 ``.doc`` to ``.docx`` using whatever this host has.

    Returns the converted bytes, or None when no converter is installed - the
    caller then tells the operator to save the order as .docx rather than
    silently producing an empty extraction.
    """
    import shutil
    import subprocess

    with tempfile.TemporaryDirectory() as work:
        src = Path(work) / "order.doc"
        src.write_bytes(blob)

        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if soffice:
            try:
                subprocess.run(
                    [soffice, "--headless", "--convert-to", "docx", "--outdir", work, str(src)],
                    check=True,
                    capture_output=True,
                    timeout=120,
                )
                out = Path(work) / "order.docx"
                if out.exists():
                    return out.read_bytes()
            except Exception as exc:
                logger.warning("soffice conversion failed: %s", exc)

        textutil = shutil.which("textutil")  # macOS
        if textutil:
            try:
                out = Path(work) / "order.docx"
                subprocess.run(
                    [textutil, "-convert", "docx", "-output", str(out), str(src)],
                    check=True,
                    capture_output=True,
                    timeout=120,
                )
                if out.exists():
                    return out.read_bytes()
            except Exception as exc:
                logger.warning("textutil conversion failed: %s", exc)

    return None


def order_text_from_bytes(
    blob: bytes,
    filename: str = "order.docx",
    password: Optional[str] = None,
) -> Tuple[str, bool]:
    """
    Plain text from an uploaded order.

    Returns ``(text, was_encrypted)``.  A ``.docx`` is tried unencrypted first,
    because most orders are not protected; only when that fails is the password
    used.  A protected document with no password given raises ``IngestError``
    naming the cause, so the UI can ask for one rather than show an empty form.
    """
    suffix = Path(filename or "").suffix.lower()

    if suffix in TEXT_SUFFIXES:
        return blob.decode("utf-8", errors="replace"), False

    if suffix == ".doc":
        converted = _convert_legacy_doc(blob)
        if converted is not None:
            return _docx_to_text(converted), False
        raise IngestError(
            "This is a legacy Word 97 (.doc) file, and no converter "
            "(LibreOffice 'soffice', or 'textutil' on macOS) is available on the "
            "serving host. Save the order as .docx and upload it again."
        )

    # .docx (and anything else we optimistically treat as one)
    try:
        return _docx_to_text(blob), False
    except Exception as plain_err:
        if not password:
            raise IngestError(
                "This document could not be opened as a .docx. If it is "
                "password-protected, supply the password and try again. "
                f"({type(plain_err).__name__})"
            ) from plain_err
        try:
            return _docx_to_text(_decrypt(blob, password, suffix or ".docx")), True
        except Exception as dec_err:
            raise IngestError(
                f"Decryption failed for {filename!r}. Check the password. "
                f"({type(dec_err).__name__}: {dec_err})"
            ) from dec_err


def order_text_from_path(path: str, password: Optional[str] = None) -> Tuple[str, bool]:
    """Plain text from an order already on this host."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        repo_root = Path(__file__).resolve().parent.parent
        candidate = repo_root / path
        if candidate.exists():
            p = candidate
    if not p.exists() or not p.is_file():
        raise IngestError(f"No such order file on this host: {path!r}")
    return order_text_from_bytes(p.read_bytes(), p.name, password)


def survey_order(text: str) -> Dict[str, Any]:
    """
    What the deterministic stages can say about an order before any model runs:
    the issuing authority, the subordinate units, and which of them the pre-flight
    sieve would gate.  Cheap, offline, and useful for showing the operator what
    the pipeline is about to do.
    """
    from LLM_Parsing.unit_pipeline import UnitFinder, UnitSlicer

    issuing_unit = UnitSlicer.extract_issuing_unit(text)
    discovered = UnitFinder.find_units(text)
    sliced = UnitSlicer.slice_document(text, discovered) if discovered else {}

    units: List[Dict[str, Any]] = []
    for unit in discovered:
        # slice_document keys its map by unit_id; normalized_name is the label.
        uid = unit.unit_id
        gated, reason = (False, "")
        if uid in sliced:
            try:
                gated, reason = UnitSlicer.is_deferred_or_empty_unit(sliced[uid])
            except Exception:  # a sieve failure must not fail the survey
                gated, reason = False, ""
        units.append(
            {
                "unitId": uid,
                "unitName": unit.normalized_name or unit.raw_name or uid,
                "echelon": unit.echelon or "",
                "gated": bool(gated),
                "gateReason": reason or "",
            }
        )

    return {
        "issuing_unit": issuing_unit,
        "units": [u["unitName"] for u in units],
        "unit_detail": units,
        "general_text_present": bool(UnitSlicer.slice_general_section(text, discovered)) if discovered else False,
        "coordination_text_present": bool(UnitSlicer.slice_coordination_section(text)),
        "line_count": len([ln for ln in text.splitlines() if ln.strip()]),
        "char_count": len(text),
    }
