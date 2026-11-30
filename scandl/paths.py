"""Application directory resolution (frozen-aware)."""

import sys
from pathlib import Path


def app_dir() -> Path:
    """Exe directory when frozen by PyInstaller, else the project root."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def config_path() -> Path:
    return app_dir() / "config.json"


def providers_dir() -> Path:
    return app_dir() / "providers"


def cookies_path() -> Path:
    return app_dir() / "cookies.json"
