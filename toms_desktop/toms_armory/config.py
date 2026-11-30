"""Application paths and defaults.

All writable state lives under the current Windows user's local application
data folder.  ``TOWEMS_ARMORY_DATA_DIR`` overrides the location for testing,
portable deployments and support diagnostics.
"""

from __future__ import annotations

import os
import platform
import uuid
from pathlib import Path

APP_NAME = "TOWEMS Armory Management"
APP_VERSION = "1.0.1"
ORGANISATION = "Tactical Operations Wings"

DEFAULT_API_BASE = "https://mrm-system.online/api"
DEFAULT_SESSION_MINUTES = 15
DEFAULT_SYNC_WEEKDAY = 6  # Sunday (Monday is 0)
DEFAULT_SYNC_HOUR = 23
DEFAULT_SYNC_MINUTE = 0


def data_dir() -> Path:
    override = os.environ.get("TOWEMS_ARMORY_DATA_DIR")
    if override:
        path = Path(override).expanduser().resolve()
    else:
        root = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        path = (
            Path(root) / "TOWEMS Armory Management"
            if root
            else Path.home() / ".towems-armory"
        )
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "armory.db"


def receipts_dir() -> Path:
    path = data_dir() / "receipts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir() -> Path:
    path = data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def exports_dir() -> Path:
    path = data_dir() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resource_path(name: str) -> Path:
    """Locate a bundled resource in source and PyInstaller builds."""
    import sys

    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return root / "resources" / name


def machine_name() -> str:
    return (
        os.environ.get("COMPUTERNAME")
        or platform.node()
        or "Armory Desktop"
    ).strip()[:255]


def machine_id() -> str:
    """A stable-enough workstation identifier for the activation audit."""
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Cryptography",
            ) as key:
                value, _kind = winreg.QueryValueEx(key, "MachineGuid")
                if value:
                    return str(value).strip()[:128]
        except OSError:
            pass
    return f"{machine_name()}:{uuid.getnode():012x}"[:128]
