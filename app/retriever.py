import os
from .rag_store import build_or_load_vectorstore
from .logger import get_logger

logger = get_logger("retriever")


def _pick_diverse(docs, k: int):
    want_types = ["schema_json", "lexicon_json", "rag_doc", "example"]
    picked = []
    seen = set()

    def key(d):
        md = d.metadata or {}
        return (md.get("type", "?"), md.get("source", "?"), (d.page_content or "")[:80])

    for t in want_types:
        for d in docs:
            md = d.metadata or {}
            if md.get("type") == t:
                kk = key(d)
                if kk not in seen:
                    picked.append(d)
                    seen.add(kk)
                    break

    for d in docs:
        if len(picked) >= k:
            break
        kk = key(d)
        if kk not in seen:
            picked.append(d)
            seen.add(kk)

    return picked[:k]


def get_context_docs(query: str, k: int = 6, rebuild: bool = False):
    """Return LangChain Document objects (with metadata) for debugging/provenance."""
    vs = build_or_load_vectorstore(rebuild=rebuild)

    fetch_k = int(os.getenv("RAG_FETCH_K", str(max(40, k * 8))))

    docs = None
    if hasattr(vs, "max_marginal_relevance_search"):
        try:
            docs = vs.max_marginal_relevance_search(query, k=fetch_k, fetch_k=fetch_k)
        except Exception:
            docs = None

    if docs is None:
        docs = vs.similarity_search(query, k=fetch_k)

    picked = _pick_diverse(docs, k=k)

    if os.getenv("RAG_DEBUG", "0").strip() == "1":
        print("\nRAG RETRIEVER RESULTS (diverse top-k):")
        for i, d in enumerate(picked, 1):
            md = d.metadata or {}
            src = md.get("source", "?")
            typ = md.get("type", "?")
            ex = md.get("example_id", "")
            tail = f" (example_id={ex})" if ex else ""
            print(f"  {i}. {typ}:{src}{tail}")
        print("")

    logger.info("Retriever returned %d diverse docs from %d candidates", len(picked), len(docs))
    for i, d in enumerate(picked, 1):
        md = d.metadata or {}
        logger.debug("  chunk %d: type=%s source=%s len=%d", i, md.get("type", "?"), md.get("source", "?"), len(d.page_content))

    return picked


def get_context(query: str, k: int = 6, rebuild: bool = False) -> list[str]:
    """Stable API used by pipeline: returns plain text chunks."""
    docs = get_context_docs(query=query, k=k, rebuild=rebuild)
    return [d.page_content for d in docs]
