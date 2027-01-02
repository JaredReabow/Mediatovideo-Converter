"""Compare a trusted Windows QA inventory to an actual production MSIX.

QA and production use their existing different JSON schemas. The comparison
covers every DLL, PYD and bundled media executable. The generated app EXE and
base-library ZIP must match the frozen bundle, stage and package. Other
executables or ZIPs are refused pending review.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from inventory_windows_runtime import windows_inventory_package

_REPOSITORY = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPOSITORY / "packaging" / "windows"))
import build_msix  # noqa: E402

TRUSTED_QA_BASELINE_PATH = _REPOSITORY / "packaging/windows/qa-baselines/windows-0.5.1-vclibs-native.json"
TRUSTED_QA_BASELINE_SHA256 = "e9970fea9a2bcd1855d8376888b85ae8c15929c757c886cb16e485b7d440398d"
TRUSTED_NATIVE_COUNT = 24

class WindowsRuntimeVerificationError(ValueError):
    """Raised with a safe message when release evidence does not match."""


_APP = "Mediatovideo Converter.exe"
_BASE_LIBRARY = "_internal/base_library.zip"
_TOOLS = frozenset({"_internal/video_tools/ffmpeg.exe", "_internal/video_tools/ffprobe.exe"})


def windows_runtime_inventory_entries(document: dict, collection: str, path_key: str) -> dict[str, str]:
    """Extract checked inventory entries, rejecting ambiguous or unsafe paths."""

    if not isinstance(document, dict) or not isinstance(document.get(collection), list):
        raise WindowsRuntimeVerificationError("Invalid inventory structure")
    entries: dict[str, str] = {}
    folded: set[str] = set()
    for entry in document[collection]:
        if not isinstance(entry, dict):
            raise WindowsRuntimeVerificationError("Invalid inventory entry")
        path, digest = entry.get(path_key), entry.get("sha256")
        if not isinstance(path, str) or not path or any(
            ord(char) < 32 or char in "\\:%" for char in path
        ) or any(part in ("", ".", "..") for part in path.split("/")):
            raise WindowsRuntimeVerificationError("Invalid inventory path")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            raise WindowsRuntimeVerificationError("Invalid inventory SHA-256")
        if path.casefold() in folded:
            raise WindowsRuntimeVerificationError("Duplicate or case-colliding inventory paths")
        folded.add(path.casefold())
        entries[path] = digest.lower()
    return entries


def windows_runtime_native_entries(entries: dict[str, str]) -> dict[str, str]:
    """Select reviewed native files and reject other executables or ZIPs."""

    native = {}
    for path, digest in entries.items():
        lower = path.lower()
        if lower.endswith((".dll", ".pyd")) or path in _TOOLS:
            native[path] = digest
        elif lower.endswith((".exe", ".zip")) and path not in {_APP, _BASE_LIBRARY}:
            raise WindowsRuntimeVerificationError("Unexpected executable or ZIP in inventory")
    return native


def windows_runtime_checked_hash(root: Path, relative: str) -> str:
    """Hash a regular payload file without following symlinks or junctions."""

    if root.is_symlink() or root.is_junction() or not root.is_dir():
        raise WindowsRuntimeVerificationError("Payload root is missing or unsafe")
    path = root
    for part in relative.split("/"):
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise WindowsRuntimeVerificationError("Payload path is unsafe")
    if not path.is_file() or path.stat().st_size == 0:
        raise WindowsRuntimeVerificationError("Required payload is missing or empty")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def windows_runtime_verify(
    qa_path: Path, qa_sha256: str, production_path: Path, package: Path, stage: Path, bundle: Path,
) -> int:
    """Verify the QA reference, MSIX stage identity and cross-build native pins."""

    if not re.fullmatch(r"[0-9a-fA-F]{64}", qa_sha256):
        raise WindowsRuntimeVerificationError("Invalid trusted QA SHA-256")
    try:
        qa_bytes = qa_path.read_bytes()
        if hashlib.sha256(qa_bytes).hexdigest() != qa_sha256.lower():
            raise WindowsRuntimeVerificationError("QA inventory SHA-256 mismatch")
        qa = windows_runtime_inventory_entries(json.loads(qa_bytes), "runtime_files", "payload")
        production_doc = json.loads(production_path.read_bytes())
        production = windows_runtime_inventory_entries(production_doc, "files", "path")
        # The existing inspector validates the packaged VCLibs dependency and x64 identity.
        build_msix.inspect_package(package)
        # The shared verifier checks each relevant archived file against stage bytes.
        actual_doc = windows_inventory_package(package, stage, {})
        actual = windows_runtime_inventory_entries(actual_doc, "runtime_files", "payload")
    except WindowsRuntimeVerificationError:
        raise
    except (OSError, ValueError, KeyError, TypeError, UnicodeError, zipfile.BadZipFile, build_msix.PackagingError) as error:
        raise WindowsRuntimeVerificationError("Cannot read or verify inventory and package evidence") from error
    if not isinstance(production_doc.get("package_sha256"), str) or production_doc["package_sha256"].lower() != actual_doc["package_sha256"]:
        raise WindowsRuntimeVerificationError("Production package SHA-256 mismatch")
    if any(name not in actual for name in (_APP, _BASE_LIBRARY)) or _APP not in production:
        raise WindowsRuntimeVerificationError("Required generated payload is missing")
    if production[_APP] != actual[_APP] or (_BASE_LIBRARY in production and production[_BASE_LIBRARY] != actual[_BASE_LIBRARY]):
        raise WindowsRuntimeVerificationError("Generated payload does not match production inventory")
    qa_native = windows_runtime_native_entries(qa)
    actual_native = windows_runtime_native_entries(actual)
    production_native = windows_runtime_native_entries(production)
    if not _TOOLS.issubset(qa_native):
        raise WindowsRuntimeVerificationError("QA media tool pins are missing")
    if len(qa_native) != len(qa):
        raise WindowsRuntimeVerificationError("QA baseline contains non-native entries")
    if set(qa_native) != set(actual_native) or set(actual_native) != set(production_native):
        raise WindowsRuntimeVerificationError("Native payload path sets differ")
    if qa_native != actual_native or actual_native != production_native:
        raise WindowsRuntimeVerificationError("Native payload SHA-256 values differ")
    try:
        for name, sha in actual.items():
            if windows_runtime_checked_hash(stage, name) != sha:
                raise WindowsRuntimeVerificationError("Staged payload does not match package")
        for name in (_APP, _BASE_LIBRARY):
            if windows_runtime_checked_hash(bundle, name) != actual[name]:
                raise WindowsRuntimeVerificationError("Generated payload does not match frozen bundle")
    except OSError as error:
        raise WindowsRuntimeVerificationError("Cannot read payload evidence") from error
    return len(qa_native)


def windows_runtime_verify_candidate(production_path: Path, package: Path, stage: Path, bundle: Path) -> int:
    """Apply the pinned 0.5.1 QA baseline to a production candidate."""

    count = windows_runtime_verify(TRUSTED_QA_BASELINE_PATH, TRUSTED_QA_BASELINE_SHA256,
                                   production_path, package, stage, bundle)
    if count != TRUSTED_NATIVE_COUNT:
        raise WindowsRuntimeVerificationError("Unexpected QA native baseline count")
    return count


def windows_runtime_main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--production-inventory", required=True, type=Path)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--bundle", required=True, type=Path)
    args = parser.parse_args()
    try:
        count = windows_runtime_verify_candidate(args.production_inventory, args.package, args.stage, args.bundle)
    except WindowsRuntimeVerificationError as error:
        print(f"Windows runtime verification failed: {error}", file=sys.stderr)
        return 1
    print(f"Verified {count} native payload hashes and generated bundle, stage and package identity.")
    return 0


if __name__ == "__main__":
    raise SystemExit(windows_runtime_main())
