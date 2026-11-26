"""
Stage 1 — Ingest & clean.

Layout-aware PDF parse (PyMuPDF) that strips footnotes/headers/footers using
font-size and page-position metadata, or a passthrough for already-plain-text
synthetic orders (data/synthetic/*.txt) so the rest of the pipeline doesn't
care which source it came from.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - exercised only when pymupdf missing
    fitz = None


@dataclass
class IngestResult:
    source_path: str
    raw_text: str
    dropped_spans: list[str]  # footnote/header/footer text removed, kept for audit, never silently discarded from the log


def _is_footnote_like(span: dict, page_height: float, body_font_size: float) -> bool:
    """Heuristic: small font near the top/bottom margin of the page is a header/footer/footnote."""
    y = span["bbox"][1]
    near_margin = y < 0.06 * page_height or y > 0.94 * page_height
    small_font = span["size"] < body_font_size - 1.0
    return near_margin and small_font


def ingest_pdf(path: Path) -> IngestResult:
    if fitz is None:
        raise RuntimeError("PyMuPDF (pymupdf) is not installed; run `pip install pymupdf`.")

    doc = fitz.open(path)
    all_sizes: list[float] = []
    # Line boundaries must survive from extraction through to the joined text —
    # segment.py's numbered-paragraph regexes match one source line at a time,
    # so flattening every span on a page into one string (as an earlier version
    # of this function did) silently destroyed all paragraph structure.
    pages_lines: list[list[list[dict]]] = []
    for page in doc:
        d = page.get_text("dict")
        lines = []
        for block in d["blocks"]:
            for line in block.get("lines", []):
                line_spans = [{"text": s["text"], "size": s["size"], "bbox": s["bbox"]} for s in line.get("spans", [])]
                lines.append(line_spans)
                all_sizes.extend(s["size"] for s in line_spans)
        pages_lines.append(lines)

    body_font_size = sorted(all_sizes)[len(all_sizes) // 2] if all_sizes else 10.0

    kept_lines: list[str] = []
    dropped: list[str] = []
    for page, lines in zip(doc, pages_lines):
        page_height = page.rect.height
        for line_spans in lines:
            line_buf = ""
            for span in line_spans:
                if _is_footnote_like(span, page_height, body_font_size):
                    if span["text"].strip():
                        dropped.append(span["text"].strip())
                    continue
                line_buf += span["text"]
            if line_buf.strip():
                kept_lines.append(line_buf)
        kept_lines.append("")  # page break

    raw_text = "\n".join(kept_lines)
    return IngestResult(source_path=str(path), raw_text=raw_text, dropped_spans=dropped)


def ingest_text(path: Path) -> IngestResult:
    """Passthrough for plain-text sources (synthetic orders). No footnote stripping needed."""
    return IngestResult(source_path=str(path), raw_text=Path(path).read_text(), dropped_spans=[])


def ingest(path: str | Path) -> IngestResult:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return ingest_pdf(path)
    return ingest_text(path)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path)
    args = ap.parse_args()
    result = ingest(args.path)
    print(result.raw_text)
    if result.dropped_spans:
        print(f"\n--- dropped {len(result.dropped_spans)} footnote/header/footer spans ---", flush=True)
