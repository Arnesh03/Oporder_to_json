import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.rag_store import build_or_load_vectorstore

if __name__ == "__main__":
    print("Rebuilding doctrinal vector store...")
    build_or_load_vectorstore(rebuild=True)
    print("Done.")
