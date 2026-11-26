"""Backward-compatible entry point for the VITALS analytics pipeline.

Delegates execution to scripts.pipeline.run_pipeline.main().
"""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PIPELINE_DIR = ROOT_DIR / "scripts" / "pipeline"

for p in [str(ROOT_DIR), str(PIPELINE_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from scripts.pipeline.run_pipeline import main

if __name__ == "__main__":
    main()
