from __future__ import annotations

from dataclasses import dataclass, field, asdict
import re
from typing import Iterable


class SectioningError(ValueError):
    """Raised when an OPORD cannot be split into required major sections."""


@dataclass(frozen=True)
class SectionSpan:
    """Location of a detected OPORD heading inside the normalized text."""

    canonical: str
    raw_heading: str
    start: int
    content_start: int
    end: int | None = None


@dataclass
class OpordSections:
    """
    Major OPORD sections used by the future multi-call extraction pipeline.

    Important design choice:
    - coordinating_instructions is separately detected for debugging.
    - execution still includes coordinating_instructions, because the Execution
      LLM call needs triggers, H-hour, ROE, phase transition and movement-control details.
    """

    header: str = ""
    terrain: str = ""
    situation: str = ""
    mission: str = ""
    execution: str = ""
    coordinating_instructions: str = ""
    sustainment: str = ""
    command_and_signal: str = ""
    detected_headings: list[dict[str, str | int]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


TOP_LEVEL_SECTION_ORDER = [
    "terrain",
    "situation",
    "mission",
    "execution",
    "sustainment",
    "command_and_signal",
]

# Terrain can be absent or minimal in some future formats, but these are required
# for the staged multi-call architecture.
REQUIRED_SECTIONS = [
    "situation",
    "mission",
    "execution",
    "sustainment",
    "command_and_signal",
]


_HEADING_ALIASES: dict[str, list[str]] = {
    "terrain": [
        r"terrain",
    ],
    "situation": [
        r"situation",
    ],
    "mission": [
        r"mission",
    ],
    "execution": [
        r"execution",
    ],
    "sustainment": [
        r"sustainment",
        r"administration\s+and\s+logistics",
        r"admin(?:istration)?\s+and\s+logistics",
        r"admin\s*/\s*logistics",
    ],
    "command_and_signal": [
        r"command\s+and\s+signal",
        r"command\s*&\s*signal",
        r"command\s+and\s+electronics",
        r"command\s*&\s*electronics",
        r"command\s+and\s+control",
    ],
    "coordinating_instructions": [
        r"coordinating\s+instructions",
        r"coordination\s+instructions",
    ],
}


def _normalize_text(text: str) -> str:
    """Normalize common text-extraction artifacts without changing content meaning."""
    if not text:
        return ""

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")
    text = text.replace("\ufeff", "")

    lines = [
        re.sub(r"[ \t]+", " ", line).rstrip()
        for line in text.split("\n")
    ]

    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _alias_group(aliases: Iterable[str]) -> str:
    return "(?:" + "|".join(aliases) + ")"


def _heading_regex_for(canonical: str) -> re.Pattern[str]:
    aliases = _HEADING_ALIASES[canonical]
    alias_pat = _alias_group(aliases)

    # Supports:
    #   1. Situation
    #   3. EXECUTION
    #   SITUATION
    #   ADMINISTRATION AND LOGISTICS
    #   c. Coordinating Instructions.
    #   21. Coordination Instructions
    #
    # The heading should occupy a line by itself or be followed only by punctuation.
    pattern = rf"""
        ^\s*
        (?:
            (?:\d+|[a-z])\s*[.)]\s*
        )?
        (?P<title>{alias_pat})
        \s*[:.\-–—]*\s*$
    """

    return re.compile(
        pattern,
        flags=re.IGNORECASE | re.MULTILINE | re.VERBOSE,
    )


def _detect_headings(text: str) -> list[SectionSpan]:
    spans: list[SectionSpan] = []

    for canonical in list(_HEADING_ALIASES.keys()):
        rx = _heading_regex_for(canonical)

        for m in rx.finditer(text):
            spans.append(
                SectionSpan(
                    canonical=canonical,
                    raw_heading=m.group(0).strip(),
                    start=m.start(),
                    content_start=m.end(),
                )
            )

    spans.sort(key=lambda s: (s.start, s.content_start))

    # Remove duplicate detections at the same text position.
    deduped: list[SectionSpan] = []
    seen_starts: set[int] = set()

    for span in spans:
        if span.start in seen_starts:
            continue

        seen_starts.add(span.start)
        deduped.append(span)

    # Add end offsets.
    with_ends: list[SectionSpan] = []

    for i, span in enumerate(deduped):
        end = deduped[i + 1].start if i + 1 < len(deduped) else len(text)

        with_ends.append(
            SectionSpan(
                canonical=span.canonical,
                raw_heading=span.raw_heading,
                start=span.start,
                content_start=span.content_start,
                end=end,
            )
        )

    return with_ends


def _slice(text: str, start: int, end: int | None) -> str:
    return text[start : end if end is not None else len(text)].strip()


def _first_span(spans: list[SectionSpan], canonical: str) -> SectionSpan | None:
    for span in spans:
        if span.canonical == canonical:
            return span

    return None


def split_opord_sections(text: str, *, strict: bool = True) -> OpordSections:
    """
    Split OPORD text into major sections for the staged multi-call pipeline.

    strict=True means:
    - fail immediately if required sections are missing
    - do NOT silently pass the full OPORD to an LLM
    """

    normalized = _normalize_text(text)

    if not normalized:
        raise SectioningError("Input OPORD text is empty after normalization.")

    spans = _detect_headings(normalized)

    by_name = {
        name: _first_span(spans, name)
        for name in _HEADING_ALIASES
    }

    missing = [
        name
        for name in REQUIRED_SECTIONS
        if by_name.get(name) is None
    ]

    if strict and missing:
        detected = (
            ", ".join(
                f"{span.canonical}='{span.raw_heading}'"
                for span in spans
            )
            or "none"
        )

        raise SectioningError(
            "Could not identify required OPORD section(s): "
            + ", ".join(missing)
            + f". Detected headings: {detected}"
        )

    first_top = min(
        (
            span.start
            for span in spans
            if span.canonical in TOP_LEVEL_SECTION_ORDER
        ),
        default=0,
    )

    sections = OpordSections()
    sections.header = _slice(normalized, 0, first_top)

    for name in TOP_LEVEL_SECTION_ORDER:
        span = by_name.get(name)

        if span is not None:
            setattr(sections, name, _slice(normalized, span.content_start, span.end))

    coord_span = by_name.get("coordinating_instructions")

    if coord_span is not None:
        sections.coordinating_instructions = _slice(
            normalized,
            coord_span.content_start,
            coord_span.end,
        )

        # Coordinating instructions should still remain part of execution.
        # We redefine execution to continue until Sustainment/Admin or Command section.
        exec_span = by_name.get("execution")

        if exec_span is not None:
            next_top_after_exec = None

            for span in spans:
                if (
                    span.start > exec_span.start
                    and span.canonical in {"sustainment", "command_and_signal"}
                ):
                    next_top_after_exec = span.start
                    break

            sections.execution = _slice(
                normalized,
                exec_span.content_start,
                next_top_after_exec,
            )

    sections.detected_headings = [
        {
            "canonical": span.canonical,
            "raw_heading": span.raw_heading,
            "start": span.start,
            "end": span.end or len(normalized),
        }
        for span in spans
    ]

    return sections


def summarize_sections(sections: OpordSections) -> dict[str, int | list[dict[str, str | int]]]:
    """Return section character counts for quick CLI/debug checks."""

    return {
        "header_chars": len(sections.header),
        "terrain_chars": len(sections.terrain),
        "situation_chars": len(sections.situation),
        "mission_chars": len(sections.mission),
        "execution_chars": len(sections.execution),
        "coordinating_instructions_chars": len(sections.coordinating_instructions),
        "sustainment_chars": len(sections.sustainment),
        "command_and_signal_chars": len(sections.command_and_signal),
        "detected_headings": sections.detected_headings,
    }