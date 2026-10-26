"""Config seam for the vendored staged pipeline.

The staged modules were written against their own config module. Re-exporting this project's
paths here means they read the same schema, the same lexicon and the same .env as everything
else, instead of carrying a second, silently diverging configuration.
"""
from __future__ import annotations

from ..config import LEXICON_JSON_PATH, ROOT_DIR, SCHEMA_JSON_PATH

# Their modules refer to the project root by this name.
REPO_ROOT = ROOT_DIR

__all__ = ["SCHEMA_JSON_PATH", "LEXICON_JSON_PATH", "REPO_ROOT", "ROOT_DIR"]
