"""Run catalog ingest from the repository root."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from ingest.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
