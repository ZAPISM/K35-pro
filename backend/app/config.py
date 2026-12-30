"""Runtime configuration for K35.

Everything is local-first. Override the data directory with K35_AGENTS_DATA and the
SQLite database file with K35_AGENTS_DB. Secrets live on disk in the data directory
(never in the repository, never returned to the browser).
"""
from __future__ import annotations

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
DATA_DIR = pathlib.Path(os.environ.get("K35_AGENTS_DATA") or (ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = pathlib.Path(os.environ.get("K35_AGENTS_DB") or (DATA_DIR / "K35.db"))
SECRET_FILE = pathlib.Path(os.environ.get("K35_AGENTS_SECRET_FILE") or (DATA_DIR / ".secret.key"))
FRONTEND_DIST = pathlib.Path(os.environ.get("K35_AGENTS_FRONTEND_DIST") or (ROOT / "frontend" / "dist"))

APP_NAME = "K35"
VERSION = "1.0.0"
DEFAULT_WORKSPACE_SLUG = "northstar-labs"

