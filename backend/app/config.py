"""Runtime configuration for K35.

Everything is local-first. Override the data directory with K35_AGENTS_DATA and the
SQLite database file with K35_AGENTS_DB. Secrets live on disk in the data directory
(never in the repository, never returned to the browser).

When running from the packaged Windows build (PyInstaller, ``sys.frozen``) the
installed program directory is read-only, so the default data directory moves to
``%LOCALAPPDATA%\\K35\\data`` and the bundled frontend is read from ``sys._MEIPASS``.
"""
from __future__ import annotations

import os
import pathlib
import sys

APP_NAME = "K35"
VERSION = "1.0.0"
DEFAULT_WORKSPACE_SLUG = "northstar-labs"

FROZEN = bool(getattr(sys, "frozen", False))

if FROZEN:
    # PyInstaller onedir: resources live next to the exe in _internal (sys._MEIPASS).
    ROOT = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(sys.executable).resolve().parent))
    DEFAULT_DATA_DIR = pathlib.Path(os.environ.get("LOCALAPPDATA") or (pathlib.Path.home() / "AppData" / "Local")) / APP_NAME / "data"
else:
    ROOT = pathlib.Path(__file__).resolve().parents[2]
    DEFAULT_DATA_DIR = ROOT / "data"

DATA_DIR = pathlib.Path(os.environ.get("K35_AGENTS_DATA") or DEFAULT_DATA_DIR)
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = pathlib.Path(os.environ.get("K35_AGENTS_DB") or (DATA_DIR / "K35.db"))
SECRET_FILE = pathlib.Path(os.environ.get("K35_AGENTS_SECRET_FILE") or (DATA_DIR / ".secret.key"))
FRONTEND_DIST = pathlib.Path(os.environ.get("K35_AGENTS_FRONTEND_DIST") or (ROOT / "frontend" / "dist"))
