"""Inventory a QA MSIX using hashes and labelled local runtime sources.

Only relative payload names, hashes, version numbers and source labels are
written. The generated report contains no binaries or local source paths.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import sqlite3
import ssl
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from urllib.parse import unquote


def windows_inventory_version(path: Path) -> str | None:
    """Read the Windows fixed file version when the API is available."""

    if os.name != "nt":
        return None
    api = ctypes.windll.version
    handle = ctypes.c_ulong()
    length = api.GetFileVersionInfoSizeW(str(path), ctypes.byref(handle))
    if not length:
        return None
    buffer = ctypes.create_string_buffer(length)
    if not api.GetFileVersionInfoW(str(path), 0, length, buffer):
        return None
    value = ctypes.c_void_p()
    size = ctypes.c_uint()
    if not api.VerQueryValueW(buffer, "\\", ctypes.byref(value), ctypes.byref(size)) or size.value < 16:
        return None
    words = ctypes.cast(value, ctypes.POINTER(ctypes.c_uint32))
    if words[0] != 0xFEEF04BD:
        return None
    high, low = words[2], words[3]
    return f"{high >> 16}.{high & 0xffff}.{low >> 16}.{low & 0xffff}"


def windows_inventory_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def windows_inventory_log_lines(data: bytes) -> list[str]:
    """Frame metadata as ordered base64 chunks with an integrity digest."""

    encoded = base64.b64encode(data).decode("ascii")
    chunks = [encoded[index:index + 3000] for index in range(0, len(encoded), 3000)]
    digest = hashlib.sha256(data).hexdigest()
    lines = [f"MEDIATOVIDEO_INVENTORY_BEGIN sha256={digest} bytes={len(data)} chunks={len(chunks)}"]
    lines.extend(f"MEDIATOVIDEO_INVENTORY_CHUNK {index}/{len(chunks)} {chunk}"
                 for index, chunk in enumerate(chunks, 1))
    lines.append(f"MEDIATOVIDEO_INVENTORY_END sha256={digest}")
    return lines


def windows_inventory_environment() -> dict:
    """Record runtime versions without exposing the host's filesystem paths."""

    versions = {
        "python": platform.python_version(),
        "pyinstaller": importlib.metadata.version("pyinstaller"),
        "openssl": ssl.OPENSSL_VERSION,
        "sqlite": sqlite3.sqlite_version,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "tcl_patch": None,
        "tk_patch": None,
    }
    try:
        import tkinter
    except ImportError:
        return versions
    try:
        interpreter = tkinter.Tcl()
        versions["tcl_patch"] = interpreter.eval("info patchlevel")
        window = tkinter.Tk()
        try:
            window.withdraw()
            versions["tk_patch"] = window.eval("set tk_patchLevel")
        finally:
            window.destroy()
    except (RuntimeError, tkinter.TclError):
        pass
    return versions


def windows_inventory_sdk_ucrt_roots(program_files_x86: Path) -> dict[str, Path]:
    """Locate only SDK UCRT x64 redistributable directories, without disclosing paths."""

    redist = program_files_x86 / "Windows Kits" / "10" / "Redist"
    roots = {}
    unversioned = redist / "ucrt" / "DLLs" / "x64"
    if unversioned.is_dir():
        roots["sdk-ucrt-unversioned"] = unversioned
    if redist.is_dir():
        for version in sorted(redist.iterdir()):
            if not version.is_dir() or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", version.name):
                continue
            candidate = version / "ucrt" / "DLLs" / "x64"
            if candidate.is_dir():
                roots["sdk-ucrt-" + version.name.replace(".", "-")] = candidate
    return roots


def windows_inventory_package(package: Path, stage: Path, roots: dict[str, Path]) -> dict:
    """Compare MSIX payload with its stage and identify byte-identical inputs."""

    with zipfile.ZipFile(package) as archive:
        files = {}
        for stored in archive.namelist():
            relative = unquote(stored).replace("\\", "/")
            path = PurePosixPath(relative)
            if path.is_absolute() or ".." in path.parts or ":" in relative:
                raise ValueError("Unsafe MSIX entry")
            key = relative.casefold()
            if key in files:
                raise ValueError("Duplicate MSIX entry")
            files[key] = (relative, stored)
        if "appxsignature.p7x" in files or "_internal/store-managed" not in files:
            raise ValueError("The QA package must be unsigned and store managed")
        wanted = {}
        for relative, stored in files.values():
            name = PurePosixPath(relative).name.lower()
            if not name.endswith((".dll", ".pyd", ".exe", ".zip")):
                continue
            data = archive.read(stored)
            path = stage.joinpath(*PurePosixPath(relative).parts)
            if path.is_symlink() or not path.is_file() or hashlib.sha256(data).hexdigest() != windows_inventory_hash(path):
                raise ValueError("Staged payload does not match MSIX")
            wanted.setdefault(name, []).append((relative, path, hashlib.sha256(data).hexdigest()))
        if not wanted:
            raise ValueError("No runtime files found")
        origins = {}
        for label, root in roots.items():
            if not root.is_dir():
                raise ValueError(f"Missing origin directory: {label}")
            paths = root.glob("*") if label == "system" else root.rglob("*")
            for path in paths:
                if path.name.lower() in wanted and path.is_file() and not path.is_symlink():
                    digest = windows_inventory_hash(path)
                    origins.setdefault((path.name.lower(), digest), set()).add(label)
        report = []
        for name, entries in sorted(wanted.items()):
            for relative, path, digest in entries:
                report.append({
                    "payload": relative,
                    "sha256": digest,
                    "file_version": windows_inventory_version(path),
                    "matching_origin_labels": sorted(origins.get((name, digest), set())),
                })
        return {"package_sha256": windows_inventory_hash(package), "runtime_files": report}


def windows_inventory_main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--origin", action="append", default=[], metavar="LABEL=PATH")
    parser.add_argument("--discover-sdk-ucrt", action="store_true",
                        help="Search installed Windows SDK x64 UCRT redistributable directories.")
    parser.add_argument("--runtime-notices", required=True, type=Path)
    parser.add_argument("--ffmpeg-notices", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--emit-log", action="store_true", help="Print framed, sanitised metadata to the job log.")
    args = parser.parse_args()
    roots = {}
    for entry in args.origin:
        label, separator, path = entry.partition("=")
        if not separator or not label.isascii() or not label.replace("-", "").isalnum() or label in roots:
            parser.error("Origin must use a unique alphanumeric LABEL=PATH")
        roots[label] = Path(path)
    sdk_roots = {}
    if args.discover_sdk_ucrt:
        program_files_x86 = os.environ.get("ProgramFiles(x86)")
        if not program_files_x86:
            raise ValueError("ProgramFiles(x86) is required to search the Windows SDK")
        sdk_roots = windows_inventory_sdk_ucrt_roots(Path(program_files_x86))
        if set(roots) & set(sdk_roots):
            raise ValueError("An SDK origin label conflicts with an explicit origin")
        roots.update(sdk_roots)
    result = windows_inventory_package(args.package, args.stage, roots)
    if args.discover_sdk_ucrt:
        result["sdk_ucrt_searched_labels"] = sorted(sdk_roots)
    with zipfile.ZipFile(args.package) as archive:
        files = {unquote(n).replace("\\", "/").casefold(): n for n in archive.namelist()}
        if archive.read(files["runtime-notices.txt"]) != args.runtime_notices.read_bytes():
            raise ValueError("The runtime notices do not match the selected QA file")
        if archive.read(files["ffmpeg-license.txt"]) != args.ffmpeg_notices.read_bytes():
            raise ValueError("The FFmpeg notices do not match the selected provider file")
        manifest = json.loads(archive.read(files["build-manifest.json"]))
        if manifest["application"]["version"] != "0.5.1" or manifest["distribution"] != "store":
            raise ValueError("Unexpected QA bundle version or distribution")
    result["runtime_environment"] = windows_inventory_environment()
    data = (json.dumps(result, indent=2) + "\n").encode("utf-8")
    args.output.write_bytes(data)
    print("Wrote QA inventory for", len(result["runtime_files"]), "runtime files")
    if args.emit_log:
        for line in windows_inventory_log_lines(data):
            print(line)


if __name__ == "__main__":
    windows_inventory_main()
