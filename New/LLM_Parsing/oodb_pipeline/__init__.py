"""
LLM_Parsing.oodb_pipeline
-------------------------
Parth Pitrubhakta's 9-stage OODB v2.0 Knowledge Extraction Pipeline.
Ingest -> Segment -> Entity Pass -> Constrained Generation -> Normalize -> 6 Validity Gates -> Export.
"""

# This package used to insert its own directory and New/ into sys.path, because
# its modules imported each other absolutely (`from generate import ...`), which
# only resolves when the package directory is itself on the path.  Those imports
# are relative now, so the path surgery is gone: importing LLM_Parsing no longer
# mutates sys.path for the whole process, and no module outside this package can
# be shadowed by a file that happens to sit next to it.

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
