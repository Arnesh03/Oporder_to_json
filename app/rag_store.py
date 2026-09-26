from __future__ import annotations

import os

from .config import VECTOR_BACKEND, EMBED_MODEL_NAME, CHROMA_DIR, FAISS_DIR
from .ingestion import load_rag_source_docs, split_docs
from .logger import get_logger

logger = get_logger("rag_store")


def _get_embeddings():
    # Avoid deprecation if you install langchain-huggingface later
    try:
        from langchain_huggingface import HuggingFaceEmbeddings  # type: ignore
        return HuggingFaceEmbeddings(model_name=EMBED_MODEL_NAME, model_kwargs={
        "local_files_only": True
    })
    except Exception:
        from langchain_community.embeddings import HuggingFaceEmbeddings
        return HuggingFaceEmbeddings(model_name=EMBED_MODEL_NAME)


def build_or_load_vectorstore(rebuild: bool = False):
    embeddings = _get_embeddings()

    docs = split_docs(load_rag_source_docs())
    logger.info("RAG chunks after split: %d", len(docs))
    if os.getenv("RAG_DEBUG", "0").strip() == "1":
        print(f"RAG chunks after split: {len(docs)}")

    if VECTOR_BACKEND == "faiss":
        from langchain_community.vectorstores import FAISS

        if FAISS_DIR.exists() and not rebuild:
            logger.info("Loading existing FAISS store from %s", FAISS_DIR)
            return FAISS.load_local(
                str(FAISS_DIR),
                embeddings,
                allow_dangerous_deserialization=True,
            )

        logger.info("Building new FAISS store...")
        vs = FAISS.from_documents(docs, embeddings)
        FAISS_DIR.mkdir(parents=True, exist_ok=True)
        vs.save_local(str(FAISS_DIR))
        logger.info("Saved FAISS store to %s", FAISS_DIR)
        return vs

    # chroma fallback
    try:
        from langchain_chroma import Chroma  # type: ignore
    except ImportError:
        from langchain_community.vectorstores import Chroma

    if CHROMA_DIR.exists() and not rebuild:
        logger.info("Loading existing Chroma store from %s", CHROMA_DIR)
        return Chroma(persist_directory=str(CHROMA_DIR), embedding_function=embeddings)
    if CHROMA_DIR.exists():
        # from_documents() appends to the persisted collection, so drop it first or every rebuild duplicates all chunks
        logger.info("Dropping existing Chroma collection in %s", CHROMA_DIR)
        Chroma(persist_directory=str(CHROMA_DIR), embedding_function=embeddings).delete_collection()
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Building new Chroma store...")
    return Chroma.from_documents(docs, embedding=embeddings, persist_directory=str(CHROMA_DIR))
