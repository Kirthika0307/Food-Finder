"""Paths shared by ingest and the catalog loader."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
CATALOG_PATH = DATA_DIR / "catalog.parquet"
META_PATH = DATA_DIR / "catalog_meta.json"
INGEST_COMMAND = "python ingest.py"
