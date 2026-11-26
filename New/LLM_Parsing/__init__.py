"""
LLM_Parsing Package
-------------------
Unified military tactical extraction engine housing all parsing pipelines:
1. Parth Pitrubhakta's 9-stage OODB v2.0 extraction pipeline (with 6 validity gates)
2. Single-Command Grounded Pipeline (13 Canonical DRDO Fields)
3. Bidirectional OODB v2-to-UI Schema Adapter (oodb_v2_to_ui_schema)
4. Multi-Call Staged OPORD Pipeline (Sectioner -> TSM -> Execution -> Support -> Merge)
5. Doctrinal Lexicons, Military Codebooks, RAG, and Vector Retrieval

100% offline, air-gapped, zero-dependency local LLM parsing via Ollama.
"""

from .multicall_pipeline import (
    run_multicall_for_text,
    run_multicall_for_file,
    run_multicall_pipeline_for_text,
    run_multicall_pipeline_for_file,
    MulticallPipelineError,
)
from .oodb_pipeline import (
    run_oodb_pipeline,
    run_oodb_cli,
    EntityRegistry,
    Normalizer,
    run_all_gates,
    GateError,
)
from .adapter_oodb_ui import (
    oodb_v2_to_ui_schema,
    single_command_to_tasking_record,
)
from .sectioner import split_opord_sections, OpordSections, SectioningError
from .single_command_pipeline import (
    run_single_command_pipeline,
    OrderRecord,
    SCHEMA_FIELDS,
    ALIASED_FIELDS,
)
from .llm_client import call_llm, llm_classify_command
from .military_lexicon import (
    CONTROL_MEASURES,
    TIMING_QUALIFIERS,
    TACTICAL_TASKS,
    ECHELONS,
    FORMATIONS,
)
from .military_tasks import MILITARY_COMMANDS

__all__ = [
    # OODB v2 & Adapter
    "run_oodb_pipeline",
    "run_oodb_cli",
    "oodb_v2_to_ui_schema",
    "single_command_to_tasking_record",
    "EntityRegistry",
    "Normalizer",
    "run_all_gates",
    "GateError",
    # Single Command
    "run_single_command_pipeline",
    "OrderRecord",
    "SCHEMA_FIELDS",
    "ALIASED_FIELDS",
    # Multi-Call Pipeline
    "run_multicall_for_text",
    "run_multicall_for_file",
    "run_multicall_pipeline_for_text",
    "run_multicall_pipeline_for_file",
    "MulticallPipelineError",
    "split_opord_sections",
    "OpordSections",
    "SectioningError",
    # Client & Lexicons
    "call_llm",
    "llm_classify_command",
    "CONTROL_MEASURES",
    "TIMING_QUALIFIERS",
    "TACTICAL_TASKS",
    "ECHELONS",
    "FORMATIONS",
    "MILITARY_COMMANDS",
]
