"""Identify the distribution policy embedded by the native build."""

import sys
from pathlib import Path

STORE_MARKER = "STORE-MANAGED"


def distribution_store_managed() -> bool:
    """Return whether the distributor owns package installation and repair."""
    root = getattr(sys, "_MEIPASS", None)
    return bool(root and (Path(root) / STORE_MARKER).is_file())


def distribution_macos_store() -> bool:
    """Return whether this process runs with the Mac App Store build policy."""
    return sys.platform == "darwin" and distribution_store_managed()
