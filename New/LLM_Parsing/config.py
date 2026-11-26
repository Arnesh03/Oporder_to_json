from __future__ import annotations
import os
from pathlib import Path

# Paths
PARSING_DIR = Path(__file__).resolve().parent
REPO_ROOT = PARSING_DIR.parent
ROOT_DIR = REPO_ROOT  # backward compatibility

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
except Exception:
    pass

# Local Air-Gapped Llama via Ollama (Zero OpenAI dependencies)
LLM_BACKEND = os.getenv("LLM_BACKEND", "ollama").strip().lower()
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
OLLAMA_EMBED_MODEL = os.getenv("OLLAMA_EMBED_MODEL", "nomic-embed-text")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.0"))
LLM_NUM_PREDICT = int(os.getenv("LLM_NUM_PREDICT", "8192"))
LLM_NUM_CTX = int(os.getenv("LLM_NUM_CTX", "32768"))

# Assets & Knowledge Base paths
ASSETS_DIR = PARSING_DIR / "assets"
if not ASSETS_DIR.exists() and (REPO_ROOT / "assets").exists():
    ASSETS_DIR = REPO_ROOT / "assets"

SCHEMA_DIR = ASSETS_DIR / "schema"
SINGLE_COMMANDS_SCHEMA_DIR = SCHEMA_DIR / "single_commands"
RAG_DOCS_DIR = ASSETS_DIR / "rag_docs"
LEXICON_DIR = ASSETS_DIR / "lexicon"
PROMPTS_DIR = ASSETS_DIR / "prompts"

SCHEMA_JSON_PATH = SCHEMA_DIR / "battalion_opord_schema_v1.json"
LEXICON_JSON_PATH = LEXICON_DIR / "battalion_opord_lexicon_v1.json"
FEWSHOT_PATH = PROMPTS_DIR / "fewshot_exemplars_v1.md"
EMBEDDINGS_CACHE_FILE = ASSETS_DIR / "embeddings_cache.json"
EMBEDDINGS_CACHE_PATH = EMBEDDINGS_CACHE_FILE

# Vector store & embeddings
VECTOR_BACKEND = os.getenv("VECTOR_BACKEND", "chroma").lower()
EMBED_MODEL_NAME = os.getenv("EMBED_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2")
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "1200"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))

CHROMA_DIR = REPO_ROOT / ".chroma_doctrine"
FAISS_DIR = REPO_ROOT / ".faiss_doctrine"

# Output & Cache Dirs
RESULTS_DIR = REPO_ROOT / "results"
PREDS_DIR = REPO_ROOT / "data" / "predictions"
METRICS_DIR = RESULTS_DIR / "metrics"

# Database Settings
DB_TYPE = os.getenv("DB_TYPE", "sqlite").lower()
SQLITE_DB_PATH = REPO_ROOT / "opord2json.db"
PG_DB = os.getenv("PG_DB", "opord_db")
PG_USER = os.getenv("PG_USER", "postgres")
PG_PASSWORD = os.getenv("PG_PASSWORD", "postgres")
PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = os.getenv("PG_PORT", "5432")

