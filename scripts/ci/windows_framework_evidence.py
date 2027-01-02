"""Collect public-safe VCLibs SDK identity and packaged PE import evidence.

This is QA evidence only: the presence of a manifest or imports does not prove
that an installed framework meets the packaged binaries' runtime requirements.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

from inventory_windows_runtime import windows_inventory_log_lines


_SOURCE = "windows-sdk-vclibs-desktop-14.0"
_MANIFEST = Path("Microsoft SDKs/Windows Kits/10/ExtensionSDKs/Microsoft.VCLibs.Desktop/14.0/SDKManifest.xml")
_IDENTITY_PART = re.compile(r"\s*([A-Za-z][A-Za-z0-9]*)\s*=\s*(?:'([^']*)'|\"([^\"]*)\"|([^,]+?))\s*(?:,|$)")
_SAFE_DLL = re.compile(r"[A-Za-z0-9_.-]{1,128}")
_SAFE_PATH_PART = re.compile(r"[A-Za-z0-9_. -]{1,128}")
_SAFE_SYMBOL = re.compile(r"[A-Za-z0-9_?@.$-]{1,256}")


def windows_framework_identity(value: str) -> dict[str, str]:
    """Parse the SDK attribute without treating commas inside quotes as separators."""

    parts = {}
    position = 0
    while position < len(value):
        match = _IDENTITY_PART.match(value, position)
        if match is None or match.end() == position:
            raise ValueError("Invalid SDK framework identity")
        key = match.group(1).lower()
        if key in parts:
            raise ValueError("Duplicate SDK framework identity field")
        parts[key] = next(part for part in match.groups()[1:] if part is not None).strip()
        position = match.end()
    name, publisher, version = (parts.get(key, "") for key in ("name", "publisher", "minversion"))
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", name):
        raise ValueError("Invalid SDK framework identity name")
    if not re.fullmatch(r"[A-Za-z0-9 =,.-]{1,256}", publisher):
        raise ValueError("Invalid SDK framework identity publisher")
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", version):
        raise ValueError("Invalid SDK framework identity version")
    result = {"name": name, "publisher": publisher, "min_version": version}
    architecture = parts.get("processorarchitecture", parts.get("architecture"))
    if architecture is not None:
        if architecture.lower() not in {"x86", "x64", "arm", "arm64", "neutral"}:
            raise ValueError("Invalid SDK framework architecture")
        result["architecture"] = architecture
    return result


def windows_framework_manifest(program_files_x86: Path) -> dict:
    """Read the fixed SDK path, returning no host filesystem path or XML text."""

    path = program_files_x86 / _MANIFEST
    if not path.is_file():
        return {"status": "unavailable", "reason": "sdk-manifest-missing", "source_label": _SOURCE}
    try:
        data = path.read_bytes()
        root = ElementTree.fromstring(data)
        values = [node.attrib["FrameworkIdentity-Retail"] for node in root.iter()
                  if "FrameworkIdentity-Retail" in node.attrib]
        if len(values) != 1:
            raise ValueError("Invalid SDK manifest")
        identity = windows_framework_identity(values[0])
    except (OSError, ValueError, ElementTree.ParseError):
        return {"status": "unavailable", "reason": "sdk-manifest-invalid", "source_label": _SOURCE}
    return {"status": "available", "source_label": _SOURCE,
            "sha256": hashlib.sha256(data).hexdigest(), "identity": identity}


def windows_framework_pe_imports(internal_dir: Path) -> dict:
    """Inspect every packaged PE for normal and delayed VC-runtime imports."""

    if not internal_dir.is_dir() or internal_dir.is_symlink() or internal_dir.is_junction():
        return {"status": "unavailable", "reason": "bundle-internal-missing-or-unsafe", "files": []}
    bundle = internal_dir.parent
    if bundle.is_symlink() or bundle.is_junction():
        return {"status": "unavailable", "reason": "bundle-missing-or-unsafe", "files": []}
    try:
        import pefile
    except ImportError:
        return {"status": "unavailable", "reason": "pefile-unavailable", "files": []}
    try:
        selected = []
        def walk_error(error: OSError) -> None:
            raise error
        for folder, directories, filenames in os.walk(bundle, onerror=walk_error, followlinks=False):
            for name in directories:
                directory = Path(folder) / name
                if directory.is_symlink() or directory.is_junction():
                    return {"status": "unavailable", "reason": "unsafe-bundle-directory", "files": []}
            for name in filenames:
                if name.lower().endswith((".dll", ".pyd", ".exe")):
                    selected.append(Path(folder) / name)
        selected.sort(key=lambda p: p.relative_to(bundle).as_posix().lower())
    except OSError:
        return {"status": "unavailable", "reason": "bundle-unreadable", "files": []}
    files = []
    for path in selected:
        relative = path.relative_to(bundle)
        if (any(not _SAFE_PATH_PART.fullmatch(part) or part in {".", ".."} for part in relative.parts)
                or path.is_symlink() or not path.is_file()):
            return {"status": "unavailable", "reason": "unsafe-packaged-file", "files": []}
        try:
            pe = pefile.PE(str(path), fast_load=True)
            try:
                pe.parse_data_directories(directories=[
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                    pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
                ])
                imports = []
                for attribute, delay in (("DIRECTORY_ENTRY_IMPORT", False), ("DIRECTORY_ENTRY_DELAY_IMPORT", True)):
                    for entry in getattr(pe, attribute, []):
                        dll = entry.dll.decode("ascii")
                        if not _SAFE_DLL.fullmatch(dll):
                            raise ValueError("Invalid import DLL name")
                        lower_dll = dll.lower()
                        if not (lower_dll == "ucrtbase.dll" or lower_dll.startswith((
                            "vcruntime", "msvcp", "msvcr", "concrt", "vcomp", "api-ms-win-crt-"
                        ))):
                            continue
                        symbols = set()
                        for item in entry.imports:
                            if item.name is None:
                                if not isinstance(item.ordinal, int) or not 0 <= item.ordinal <= 65535:
                                    raise ValueError("Invalid import ordinal")
                                symbols.add(f"ordinal:{item.ordinal}")
                            else:
                                symbol = item.name.decode("ascii")
                                if not _SAFE_SYMBOL.fullmatch(symbol):
                                    raise ValueError("Invalid import symbol")
                                symbols.add(symbol)
                        imports.append({"dll": dll, "delay_load": delay, "symbols": sorted(symbols)})
                imports.sort(key=lambda item: (item["dll"].lower(), item["delay_load"]))
            finally:
                pe.close()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except Exception:  # Invalid PE data or unavailable libraries must not leak host paths.
            return {"status": "unavailable", "reason": "pe-import-read-failed", "files": []}
        files.append({"payload": relative.as_posix(), "sha256": digest, "imports": imports})
    required = {"mediatovideo converter.exe", "_internal/python314.dll", "_internal/vcruntime140.dll",
                "_internal/vcruntime140_1.dll", "_internal/video_tools/ffmpeg.exe", "_internal/video_tools/ffprobe.exe"}
    selected_names = {p.relative_to(bundle).as_posix().lower() for p in selected}
    missing = sorted(required - selected_names)
    if not any(name.startswith("_internal/") and name.endswith(".pyd") for name in selected_names):
        missing.append("_internal/*.pyd")
    return {"status": "available" if not missing else "incomplete",
            "missing_required": missing, "files": files}


def windows_framework_main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--internal", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--emit-log", action="store_true")
    args = parser.parse_args()
    pf = os.environ.get("ProgramFiles(x86)")
    manifest = windows_framework_manifest(Path(pf)) if pf else {
        "status": "unavailable", "reason": "program-files-x86-unavailable", "source_label": _SOURCE,
    }
    report = {"framework_sdk_manifest": manifest, "pe_import_evidence": windows_framework_pe_imports(args.internal)}
    data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode("utf-8")
    args.output.write_bytes(data)
    if args.emit_log:
        for line in windows_inventory_log_lines(data):
            print(line.replace("MEDIATOVIDEO_INVENTORY_", "MEDIATOVIDEO_FRAMEWORK_", 1))
    print("Framework and import evidence statuses:", manifest["status"], report["pe_import_evidence"]["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(windows_framework_main())
