from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

try:
    from .context_card import normalize_tsm_output, validate_tsm_output, coerce_tsm_raw
    from .execution_contract import normalize_execution_output, validate_execution_output, coerce_execution_raw
    from .llm_client import call_llm
    from .merge_partials import merge_stage_outputs
    from .sectioner import split_opord_sections
    from .segment_prompts import (
        build_execution_prompt,
        build_support_prompt,
        build_tsm_prompt,
    )
    from .support_contract import normalize_support_output, validate_support_output, coerce_support_raw
    from .config import SCHEMA_JSON_PATH, LEXICON_JSON_PATH, REPO_ROOT
except ImportError:
    from LLM_Parsing.context_card import normalize_tsm_output, validate_tsm_output, coerce_tsm_raw
    from LLM_Parsing.execution_contract import normalize_execution_output, validate_execution_output, coerce_execution_raw
    from LLM_Parsing.llm_client import call_llm
    from LLM_Parsing.merge_partials import merge_stage_outputs
    from LLM_Parsing.sectioner import split_opord_sections
    from LLM_Parsing.segment_prompts import (
        build_execution_prompt,
        build_support_prompt,
        build_tsm_prompt,
    )
    from LLM_Parsing.support_contract import normalize_support_output, validate_support_output, coerce_support_raw
    from LLM_Parsing.config import SCHEMA_JSON_PATH, LEXICON_JSON_PATH, REPO_ROOT

ROOT = REPO_ROOT


class MulticallPipelineError(RuntimeError):
    """Raised when the staged multi-call pipeline fails."""


def _read_text_or_docx(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        import docx

        document = docx.Document(str(path))

        return "\n".join(
            (paragraph.text or "").strip()
            for paragraph in document.paragraphs
            if (paragraph.text or "").strip()
        )

    return path.read_text(encoding="utf-8", errors="ignore")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _safe_name(value: str) -> str:
    return (
        value.replace("/", "__")
        .replace(":", "_")
        .replace("\\", "_")
        .replace(" ", "_")
    )


def _extract_json_text(raw: str) -> str:
    """
    Extract first balanced JSON object from markdown or raw LLM output.
    """

    text = raw.strip()

    if text.startswith("```"):
        text = text.strip("`").strip()

        if text.lower().startswith("json"):
            text = text[4:].strip()

    start = text.find("{")

    if start == -1:
        raise ValueError("No JSON object start '{' found in LLM output.")

    depth = 0
    in_string = False
    escape = False

    for index in range(start, len(text)):
        char = text[index]

        if escape:
            escape = False
            continue

        if char == "\\":
            escape = True
            continue

        if char == '"':
            in_string = not in_string
            continue

        if in_string:
            continue

        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1

            if depth == 0:
                return text[start : index + 1]

    raise ValueError("Could not find balanced closing '}' for JSON object.")


def _parse_llm_json(raw: str) -> dict[str, Any]:
    return json.loads(_extract_json_text(raw))


def _call_stage_json(
    *,
    stage_name: str,
    prompt: str,
    artifact_dir: Optional[Path] = None,
    save_artifacts: bool = False,
) -> dict[str, Any]:
    """
    Call local LLM for one stage and parse its JSON output.
    """

    if save_artifacts and artifact_dir:
        _write_text(artifact_dir / f"debug_{stage_name}_prompt.txt", prompt)

    raw_output = call_llm(prompt, format_json=True)

    if save_artifacts and artifact_dir:
        _write_text(artifact_dir / f"{stage_name}_raw_output.txt", raw_output)

    try:
        return _parse_llm_json(raw_output)
    except Exception as error:
        if save_artifacts and artifact_dir:
            _write_text(
                artifact_dir / f"{stage_name}_parse_error.txt",
                str(error),
            )

        raise MulticallPipelineError(
            f"{stage_name} stage returned unparsable JSON: {error}"
        ) from error


def run_multicall_for_text(
    *,
    text: str,
    doc_id: str = "opord_doc",
    backend: str = "ollama",
    model: str = "",
    artifact_dir: str | Path | None = None,
    save_artifacts: bool = False,
) -> dict[str, Any]:
    """
    Run the complete staged multi-call pipeline directly from in-memory OPORD text.
    100% air-gapped local Llama.

    Stages:
    1. Sectioner (metadata, terrain, enemy, own, mission, execution, sustainment, command_signal)
    2. TSM extractor (metadata, terrain, situation, mission)
    3. Execution extractor (phases, grouping, locations, tasks, control_measures)
    4. Support/Command extractor (sustainment, command_and_signal)
    5. Deterministic merger (battalion_opord_schema_v1)
    """
    os.environ["LLM_BACKEND"] = backend
    if model:
        os.environ["OLLAMA_MODEL"] = model

    model_name = model or os.getenv("OLLAMA_MODEL", "llama3.2")

    if artifact_dir is not None:
        art_dir = Path(artifact_dir)
        art_dir.mkdir(parents=True, exist_ok=True)
    elif save_artifacts:
        art_dir = ROOT / "artifacts" / "multicall" / doc_id / _safe_name(model_name)
        art_dir.mkdir(parents=True, exist_ok=True)
    else:
        art_dir = None

    schema_path = SCHEMA_JSON_PATH if SCHEMA_JSON_PATH.exists() else (ROOT / "assets" / "schema" / "battalion_opord_schema_v1.json")
    lexicon_path = LEXICON_JSON_PATH if LEXICON_JSON_PATH.exists() else (ROOT / "assets" / "lexicon" / "battalion_opord_lexicon_v1.json")

    schema = _load_json(schema_path)
    lexicon = _load_json(lexicon_path)

    sections = split_opord_sections(text, strict=False)

    # -------------------------
    # Stage 1: TSM
    # -------------------------
    tsm_prompt = build_tsm_prompt(
        sections=sections,
        schema_template=schema,
        lexicon=lexicon,
    )

    tsm_raw = _call_stage_json(
        stage_name="tsm",
        prompt=tsm_prompt,
        artifact_dir=art_dir,
        save_artifacts=save_artifacts,
    )

    tsm_raw = coerce_tsm_raw(tsm_raw)
    tsm_errors = validate_tsm_output(tsm_raw)

    if tsm_errors:
        if save_artifacts and art_dir:
            _write_json(art_dir / "tsm_invalid.json", tsm_raw)
            _write_json(art_dir / "tsm_errors.json", tsm_errors)

        raise MulticallPipelineError(f"TSM validation failed: {tsm_errors}")

    tsm_output = normalize_tsm_output(tsm_raw)

    if save_artifacts and art_dir:
        _write_json(art_dir / "tsm_normalized_output.json", tsm_output)

    # -------------------------
    # Stage 2: Execution
    # -------------------------
    execution_prompt = build_execution_prompt(
        sections=sections,
        schema_template=schema,
        lexicon=lexicon,
        tsm_output=tsm_output,
    )

    execution_raw = _call_stage_json(
        stage_name="execution",
        prompt=execution_prompt,
        artifact_dir=art_dir,
        save_artifacts=save_artifacts,
    )

    execution_raw = coerce_execution_raw(execution_raw)
    execution_errors = validate_execution_output(execution_raw)

    if execution_errors:
        if save_artifacts and art_dir:
            _write_json(art_dir / "execution_invalid.json", execution_raw)
            _write_json(art_dir / "execution_errors.json", execution_errors)

        raise MulticallPipelineError(f"Execution validation failed: {execution_errors}")

    execution_output = normalize_execution_output(execution_raw)

    if save_artifacts and art_dir:
        _write_json(art_dir / "execution_normalized_output.json", execution_output)

    # -------------------------
    # Stage 3: Support/Command
    # -------------------------
    support_prompt = build_support_prompt(
        sections=sections,
        schema_template=schema,
        lexicon=lexicon,
        tsm_output=tsm_output,
        execution_output=execution_output,
    )

    support_raw = _call_stage_json(
        stage_name="support",
        prompt=support_prompt,
        artifact_dir=art_dir,
        save_artifacts=save_artifacts,
    )

    support_raw = coerce_support_raw(support_raw)
    support_errors = validate_support_output(support_raw)

    if support_errors:
        if save_artifacts and art_dir:
            _write_json(art_dir / "support_invalid.json", support_raw)
            _write_json(art_dir / "support_errors.json", support_errors)

        raise MulticallPipelineError(f"Support validation failed: {support_errors}")

    support_output = normalize_support_output(support_raw)

    if save_artifacts and art_dir:
        _write_json(art_dir / "support_normalized_output.json", support_output)

    # -------------------------
    # Stage 4: Merge
    # -------------------------
    final_json = merge_stage_outputs(
        schema_template=schema,
        tsm_output=tsm_output,
        execution_output=execution_output,
        support_output=support_output,
    )

    if save_artifacts and art_dir:
        _write_json(art_dir / "final_merged_output.json", final_json)

    return final_json


def run_multicall_for_file(
    *,
    opord_path: str | Path,
    backend: str = "ollama",
    model: str = "",
    artifact_dir: str | Path | None = None,
    save_artifacts: bool = True,
) -> dict[str, Any]:
    """
    Run the complete staged multi-call pipeline for one OPORD file using local Llama.
    """
    opord_path = Path(opord_path)
    if not opord_path.exists():
        raise FileNotFoundError(f"OPORD file not found: {opord_path}")

    text = _read_text_or_docx(opord_path)
    example_id = opord_path.stem

    return run_multicall_for_text(
        text=text,
        doc_id=example_id,
        backend=backend,
        model=model,
        artifact_dir=artifact_dir,
        save_artifacts=save_artifacts,
    )


# Function aliases for consistency
run_multicall_pipeline_for_file = run_multicall_for_file
run_multicall_pipeline_for_text = run_multicall_for_text