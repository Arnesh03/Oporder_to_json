from pathlib import Path
import os

ROOT_DIR = Path(__file__).resolve().parents[1]

# Load .env automatically (so uv run works without "source .env")
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
except Exception:
    pass

RAG_DOCS_DIR = ROOT_DIR / "assets" / "rag_docs"

SCHEMA_JSON_PATH = ROOT_DIR / "assets" / "schema" / "battalion_opord_schema_v1.json"
LEXICON_JSON_PATH = ROOT_DIR / "assets" / "lexicon" / "battalion_opord_lexicon_v1.json"

VECTOR_BACKEND = os.getenv("VECTOR_BACKEND", "chroma").lower()
EMBED_MODEL_NAME = os.getenv("EMBED_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "1200"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))

CHROMA_DIR = ROOT_DIR / ".chroma_doctrine"
FAISS_DIR = ROOT_DIR / ".faiss_doctrine"

RESULTS_DIR = ROOT_DIR / "results"
PREDS_DIR = RESULTS_DIR / "preds"
METRICS_DIR = RESULTS_DIR / "metrics"
