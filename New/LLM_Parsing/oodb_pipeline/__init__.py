"""
LLM_Parsing.oodb_pipeline
-------------------------
Parth Pitrubhakta's 9-stage OODB v2.0 Knowledge Extraction Pipeline.
Ingest -> Segment -> Entity Pass -> Constrained Generation -> Normalize -> 6 Validity Gates -> Export.
"""

import os
import sys
from pathlib import Path

# Ensure this directory and root are in sys.path for internal module imports
_CURRENT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _CURRENT_DIR.parent.parent

if str(_CURRENT_DIR) not in sys.path:
    sys.path.insert(0, str(_CURRENT_DIR))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from .run_pipeline import run as run_oodb_pipeline, main as run_oodb_cli
from .ingest import ingest, IngestResult
from .segment import segment, Node
from .entity_pass import EntityRegistry, annotate, AnnotatedNode
from .generate import call_model, evidence_check, TABLE_NAMES
from .normalize import Normalizer
from .validity_gates import run_all_gates, GateError

__all__ = [
    "run_oodb_pipeline",
    "run_oodb_cli",
    "ingest",
    "IngestResult",
    "segment",
    "Node",
    "EntityRegistry",
    "annotate",
    "AnnotatedNode",
    "call_model",
    "evidence_check",
    "TABLE_NAMES",
    "Normalizer",
    "run_all_gates",
    "GateError",
]
