import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os
from app.pipeline import run_pipeline_for_file


if __name__ == "__main__":
    ex = os.getenv("EXAMPLE_ID", "BN_OPORD_EASY_3")
    path = f"assets/examples/{ex}/{ex}.docx"
    run_pipeline_for_file(path, k=6, rebuild_vs=False)
