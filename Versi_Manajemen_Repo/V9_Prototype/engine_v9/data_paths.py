"""Per-user local storage paths for the V9 recovery journal.

Path resolution is deterministic and does not create directories. SQLite journal
construction creates the parent directory later, on the bootstrap worker.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping


APP_DIRECTORY_NAME = "GitHubTransferTool"
V9_DIRECTORY_NAME = "V9"
JOURNAL_FILENAME = "recovery.sqlite3"


def default_v9_data_directory(
    *,
    environ: Mapping[str, str] | None = None,
    home: str | Path | None = None,
    platform: str | None = None,
) -> Path:
    env = os.environ if environ is None else environ
    system = sys.platform if platform is None else platform
    home_path = Path.home() if home is None else Path(home)

    if system.startswith("win"):
        local_app_data = env.get("LOCALAPPDATA")
        if not local_app_data or not local_app_data.strip():
            raise RuntimeError("LOCALAPPDATA tidak tersedia; lokasi data V9 tidak dapat ditentukan dengan aman.")
        base = Path(local_app_data)
    elif system == "darwin":
        base = home_path / "Library" / "Application Support"
    else:
        xdg_data_home = env.get("XDG_DATA_HOME")
        if xdg_data_home and xdg_data_home.strip():
            base = Path(xdg_data_home)
        else:
            base = home_path / ".local" / "share"

    if not base.is_absolute():
        raise RuntimeError("Lokasi data V9 harus berupa path absolut; fallback relatif tidak diizinkan.")
    return base / APP_DIRECTORY_NAME / V9_DIRECTORY_NAME


def default_v9_database_path(**kwargs) -> Path:
    """Return the canonical per-user SQLite journal path without creating it."""
    return default_v9_data_directory(**kwargs) / JOURNAL_FILENAME
