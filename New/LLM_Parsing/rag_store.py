from __future__ import annotations

import os

from .config import VECTOR_BACKEND, EMBED_MODEL_NAME, CHROMA_DIR, FAISS_DIR
from .ingestion import load_rag_source_docs, split_docs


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
    if os.getenv("RAG_DEBUG", "0").strip() == "1":
        print(f"RAG chunks after split: {len(docs)}")

    if VECTOR_BACKEND == "faiss":
        from langchain_community.vectorstores import FAISS

        if FAISS_DIR.exists() and not rebuild:
            return FAISS.load_local(
                str(FAISS_DIR),
                embeddings,
                allow_dangerous_deserialization=True,
            )

        vs = FAISS.from_documents(docs, embeddings)
        FAISS_DIR.mkdir(parents=True, exist_ok=True)
        vs.save_local(str(FAISS_DIR))
        return vs

    # chroma fallback
    try:
        from langchain_chroma import Chroma  # type: ignore
        if CHROMA_DIR.exists() and not rebuild:
            return Chroma(persist_directory=str(CHROMA_DIR), embedding_function=embeddings)
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        return Chroma.from_documents(docs, embedding=embeddings, persist_directory=str(CHROMA_DIR))
    except Exception:
        from langchain_community.vectorstores import Chroma
        if CHROMA_DIR.exists() and not rebuild:
            return Chroma(persist_directory=str(CHROMA_DIR), embedding_function=embeddings)
        CHROMA_DIR.mkdir(parents=True, exist_ok=True)
        return Chroma.from_documents(docs, embedding=embeddings, persist_directory=str(CHROMA_DIR))
