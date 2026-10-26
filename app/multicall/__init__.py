"""Staged multi-call OPORD extraction.

Adapted from the LLM_Parsing package by Parth Pitrubhakta (M25CSE022). One OPORD is extracted in
four passes — sectioner, then situation/mission, then execution, then support — and merged
deterministically onto this project's battalion_opord_schema_v1 template.

Why it earns its place next to the single-call path: a whole order in one request has to fit the
prompt and the entire answer inside one context window, which is what truncated long documents
and made the model drop whole sections. Four smaller requests each have room, the merger starts
from the full template so no top-level key can go missing, and references are healed afterwards.
"""
from .multicall_pipeline import run_multicall_for_file, run_multicall_for_text  # noqa: F401

__all__ = ["run_multicall_for_file", "run_multicall_for_text"]
