"""The per-user data directory for data that cheme-as-code does not ship and a user fetches.

``$CHEME_DATA_DIR`` if set, else the platform's user data directory: ``~/Library/Application
Support/cheme-as-code`` (macOS), ``%LOCALAPPDATA%\\cheme-as-code`` (Windows),
``$XDG_DATA_HOME/cheme-as-code`` or ``~/.local/share/cheme-as-code`` (elsewhere). Nothing is
created here; the code that writes a dataset creates its directory.

The per-user cache directory (:func:`user_cache_dir`) holds what can be computed again and is
only kept to save time, such as ``cheme serve``'s layout answers (ADR 0101):
``$CHEME_CACHE_DIR`` if set, else ``~/Library/Caches/cheme-as-code`` (macOS),
``%LOCALAPPDATA%\\cheme-as-code\\Cache`` (Windows), ``$XDG_CACHE_HOME/cheme-as-code`` or
``~/.cache/cheme-as-code`` (elsewhere). Deleting it at any time is safe.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "cheme-as-code"
ENV_VAR = "CHEME_DATA_DIR"
CACHE_ENV_VAR = "CHEME_CACHE_DIR"


def user_data_dir() -> Path:
    """The directory fetched datasets are written to and read from."""
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / APP_NAME


def user_cache_dir() -> Path:
    """The directory of caches: anything in it can be deleted and is computed again."""
    override = os.environ.get(CACHE_ENV_VAR)
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        return (Path(local) if local else Path.home() / "AppData" / "Local") / APP_NAME / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / APP_NAME
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / APP_NAME
