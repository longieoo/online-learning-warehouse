"""Standalone Streamlit Community Cloud / Parquet demo entrypoint."""

import os
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DW_BACKEND", "parquet")
os.environ["DW_DASHBOARD_ALLOW_PIPELINE"] = "0"

runpy.run_path(str(ROOT / "demo" / "app.py"), run_name="__main__")
