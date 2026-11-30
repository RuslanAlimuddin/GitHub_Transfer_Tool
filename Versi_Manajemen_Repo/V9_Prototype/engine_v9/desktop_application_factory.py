"""Default local desktop application factory for V9.

This factory only resolves configuration and constructs in-memory owners. It
does not open/create the SQLite database; that happens later on the bootstrap
worker when ApplicationHost.start() runs.
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

from .application_host import ApplicationHost
from .data_paths import default_v9_database_path
from .recovery_center_application import RecoveryCenterApplication


def create_default_v9_application(
    root,
    *,
    environ: Mapping[str, str] | None = None,
    home: str | Path | None = None,
    platform: str | None = None,
    host_options: dict | None = None,
    application_options: dict | None = None,
) -> RecoveryCenterApplication:
    """Construct composition using the canonical per-user journal location."""
    database_path = default_v9_database_path(
        environ=environ,
        home=home,
        platform=platform,
    )
    host = ApplicationHost(database_path, **(host_options or {}))
    return RecoveryCenterApplication(
        root,
        host,
        **(application_options or {}),
    )
