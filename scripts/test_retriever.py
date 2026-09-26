import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.retriever import get_context_docs


def _clip(s: str, n: int = 220) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else (s[:n] + " ...")


if __name__ == "__main__":
    query = os.getenv(
        "RAG_TEST_QUERY",
        "battalion opord schema lexicon tasks units phases control measures",
    )
    k = int(os.getenv("RAG_K", "8"))
    rebuild = os.getenv("RAG_REBUILD", "0").strip() == "1"

    docs = get_context_docs(query=query, k=k, rebuild=rebuild)

    print(f"\nQUERY: {query}\nK={k} rebuild={rebuild}\n")
    for i, d in enumerate(docs, 1):
        md = d.metadata or {}
        print(f"[{i}] type={md.get('type','?')} source={md.get('source','?')} example_id={md.get('example_id','')}")
        print("    ", _clip(d.page_content))
        print("")
