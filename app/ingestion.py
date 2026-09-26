from __future__ import annotations

import os
from pathlib import Path
from typing import List

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from .config import (
    ROOT_DIR,
    RAG_DOCS_DIR,
    SCHEMA_JSON_PATH,
    LEXICON_JSON_PATH,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
)

ASSETS_EXAMPLES_DIR = ROOT_DIR / "assets" / "examples"


def _read_text(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="ignore").strip()


def _read_docx(p: Path) -> str:
    from docx import Document as DocxDocument  # python-docx
    d = DocxDocument(str(p))
    lines = []
    for para in d.paragraphs:
        t = (para.text or "").strip()
        if t:
            lines.append(t)
    return "\n".join(lines).strip()


def _example_ids() -> List[str]:
    # Set like: RAG_EXAMPLE_IDS=BN_OPORD_EASY_1,BN_OPORD_EASYMED_1
    s = os.getenv("RAG_EXAMPLE_IDS", "BN_OPORD_EASY_1,BN_OPORD_EASYMED_1")
    ids = [x.strip() for x in s.split(",") if x.strip()]

    # Default cap stays 2 (cheap + stable), but allow override.
    # Supported env names (new + fallback):
    #   RAG_EXAMPLE_MAX=2
    #   RAG_MAX_EXAMPLES=2
    max_n = os.getenv("RAG_EXAMPLE_MAX", os.getenv("RAG_MAX_EXAMPLES", "2")).strip()
    try:
        n = int(max_n)
    except Exception:
        n = 2

    if n <= 0:
        return []
    return ids[:n]


def load_rag_source_docs() -> list[Document]:
    docs: list[Document] = []

    # 1) MD guides
    md_files = sorted(Path(RAG_DOCS_DIR).glob("*.md"))
    for p in md_files:
        docs.append(
            Document(
                page_content=_read_text(p),
                metadata={"source": p.name, "type": "rag_doc"},
            )
        )

    # 2) Schema + lexicon JSON (as plain text docs for retrieval)
    if SCHEMA_JSON_PATH.exists():
        docs.append(
            Document(
                page_content=_read_text(SCHEMA_JSON_PATH),
                metadata={"source": SCHEMA_JSON_PATH.name, "type": "schema_json"},
            )
        )

    if LEXICON_JSON_PATH.exists():
        docs.append(
            Document(
                page_content=_read_text(LEXICON_JSON_PATH),
                metadata={"source": LEXICON_JSON_PATH.name, "type": "lexicon_json"},
            )
        )

    # 3) Two example pairs (docx + gold json combined)
    for ex_id in _example_ids():
        ex_dir = ASSETS_EXAMPLES_DIR / ex_id
        docx_path = ex_dir / f"{ex_id}.docx"
        gold_path = ex_dir / f"{ex_id}.json"

        if not docx_path.exists() or not gold_path.exists():
            # skip silently (or raise if you prefer)
            continue

        opord_text = _read_docx(docx_path)
        gold_json = _read_text(gold_path)

        blob = (
            f"EXAMPLE_ID: {ex_id}\n"
            f"=== OPORD TEXT ===\n{opord_text}\n\n"
            f"=== GOLD JSON ===\n{gold_json}\n"
        )

        docs.append(
            Document(
                page_content=blob,
                metadata={"source": f"{ex_id}.example", "type": "example", "example_id": ex_id},
            )
        )

    # Optional: quick sanity print
    if os.getenv("RAG_DEBUG", "0").strip() == "1":
        print("RAG MANIFEST:")
        for d in docs:
            print(" -", d.metadata)

    return docs


def split_docs(docs: list[Document]) -> list[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n## ", "\n# ", "\n- ", "\n\n", "\n", " "],
    )
    return splitter.split_documents(docs)
