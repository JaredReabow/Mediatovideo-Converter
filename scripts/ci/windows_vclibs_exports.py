"""Compare packaged VCRUNTIME imports with signed SDK framework exports.

This QA-only check reports static export evidence; it does not establish loader
resolution, operating-system UCRT compatibility or Store installation behavior.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

from inventory_windows_runtime import windows_inventory_log_lines
from windows_framework_evidence import windows_framework_manifest, windows_framework_pe_imports


_SOURCE = "windows-sdk-vclibs-desktop-14.0-retail-x64"
_APPX = Path("Microsoft SDKs/Windows Kits/10/ExtensionSDKs/Microsoft.VCLibs.Desktop/14.0/Appx/Retail/x64/Microsoft.VCLibs.x64.14.00.Desktop.appx")
_HASH_METHOD = "http://www.w3.org/2001/04/xmlenc#sha256"


class WindowsVCLibsEvidenceError(ValueError):
    """A safe, path-free reason why the evidence cannot support a match."""


def windows_vclibs_signature(package: Path, program_files_x86: Path, publisher: str) -> tuple[str, dict]:
    """Verify trust and expose only fixed diagnostic stages and byte counts."""

    diag = {"stage": "signtool-discovery", "signtool_exit_code": None, "powershell_exit_code": None,
            "stdin_bytes_expected": None, "stdin_bytes_received": None}
    root = program_files_x86 / "Windows Kits" / "10" / "bin"
    try:
        candidates = [p for p in root.glob("*/x64/signtool.exe")
                      if re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", p.parent.parent.name) and p.is_file()]
        if not candidates:
            return "signtool-unavailable", diag
        tool = max(candidates, key=lambda p: tuple(int(n) for n in p.parent.parent.name.split(".")))
        diag["stage"] = "signtool-startup"
        result = subprocess.run([str(tool), "verify", "/pa", str(package)], capture_output=True, timeout=90, check=False)
        diag["signtool_exit_code"] = result.returncode
        if result.returncode:
            diag["stage"] = "signtool-verification"
            return "signature-untrusted", diag
        diag["stage"] = "signature-footprint"
        try:
            with zipfile.ZipFile(package) as archive:
                members = windows_vclibs_members(archive)
                item = members.get("appxsignature.p7x")
                if item is None or item.file_size <= 4 or item.file_size > 4 * 1024 * 1024:
                    return "signer-structure-invalid", diag
                signature = archive.read(item)
                if not signature.startswith(b"PKCX"):
                    return "signer-structure-invalid", diag
                der = signature[4:]
        except (OSError, ValueError, zipfile.BadZipFile, KeyError):
            return "signer-structure-invalid", diag
        diag["stdin_bytes_expected"] = len(der)
        diag["stage"] = "powershell-startup"
        system_root = os.environ.get("SystemRoot")
        if not system_root:
            return "signer-check-unavailable", diag
        powershell = Path(system_root) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        # Only a fixed numeric marker is returned. Never emit exception text,
        # process paths, certificate bytes or the DER supplied on stdin.
        command = ("$ErrorActionPreference = 'Stop'; "
                   "function done([int]$c,[int]$n) { [Console]::Out.Write('MVSC1|' + $c + '|' + $n); exit $c }; "
                   "try { Add-Type -AssemblyName System.Security } catch { done 11 -1 }; "
                   "try { $data = [System.IO.MemoryStream]::new(); "
                   "[Console]::OpenStandardInput().CopyTo($data); $n = [int]$data.Length } catch { done 12 -1 }; "
                   "if ($n -ne [int]$env:MEDIATOVIDEO_QA_DER_BYTES) { done 13 $n }; "
                   "try { $cms = [System.Security.Cryptography.Pkcs.SignedCms]::new(); "
                   "$cms.Decode($data.ToArray()) } catch { done 14 $n }; "
                   "if ($cms.SignerInfos.Count -ne 1) { done 15 $n }; "
                   "try { $cms.CheckSignature($false) } catch { done 16 $n }; "
                   "try { $signer = $cms.SignerInfos[0].Certificate; if (!$signer) { done 17 $n }; "
                   "if ($signer.Subject -ne $env:MEDIATOVIDEO_QA_PUBLISHER) { done 18 $n } } catch { done 17 $n }; "
                   "done 0 $n")
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", command],
                                env={**os.environ, "MEDIATOVIDEO_QA_PUBLISHER": publisher,
                                     "MEDIATOVIDEO_QA_DER_BYTES": str(len(der))},
                                input=der, capture_output=True, timeout=90, check=False)
        diag["powershell_exit_code"] = result.returncode
        marker = re.fullmatch(rb"MVSC1\|(0|1[1-8])\|(-?[0-9]+)", result.stdout or b"")
        if not marker:
            diag["stage"] = "powershell-no-diagnostic"
            return "signer-check-unavailable", diag
        code, received = int(marker.group(1)), int(marker.group(2))
        if (code != result.returncode or received < -1 or received > 4 * 1024 * 1024
                or (code in {0, 14, 15, 16, 17, 18} and received != len(der))
                or (code in {11, 12} and received != -1)
                or (code == 13 and (received < 0 or received == len(der)))):
            diag["stage"] = "powershell-invalid-diagnostic"
            return "signer-check-unavailable", diag
        diag["stdin_bytes_received"] = None if received == -1 else received
        stages = {0: "verified", 11: "assembly-load", 12: "stdin-read", 13: "stdin-length-mismatch",
                  14: "cms-decode", 15: "signer-count", 16: "cms-signature-or-chain-verification",
                  17: "signer-certificate", 18: "signer-publisher"}
        diag["stage"] = stages[code]
        status = {0: "verified", 15: "signer-structure-invalid", 17: "signer-structure-invalid",
                  18: "signer-publisher-mismatch"}.get(code, "signer-check-unavailable")
        return status, diag
    except (OSError, subprocess.SubprocessError, ValueError):
        return "signature-check-unavailable", diag


def windows_vclibs_version(value: str) -> tuple[int, int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){3}", value):
        raise WindowsVCLibsEvidenceError("invalid-package-version")
    version = tuple(int(part) for part in value.split("."))
    if any(part > 65535 for part in version):
        raise WindowsVCLibsEvidenceError("invalid-package-version")
    return version


def windows_vclibs_members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Index safe ZIP members without permitting case or URI alias collisions."""

    members = {}
    for item in archive.infolist():
        path = unquote(item.filename).replace("\\", "/")
        if path.endswith("/"):
            continue
        if (not path or any(c in path for c in ":%") or any(ord(c) < 32 for c in path)
                or any(part in {"", ".", ".."} for part in path.split("/"))):
            raise WindowsVCLibsEvidenceError("unsafe-package-entry")
        key = path.casefold()
        if key in members:
            raise WindowsVCLibsEvidenceError("duplicate-package-entry")
        members[key] = item
    return members


def windows_vclibs_blockmap(archive: zipfile.ZipFile, members: dict) -> dict:
    """Read the signed block map and index each file without ambiguous aliases."""

    if "appxblockmap.xml" not in members:
        raise WindowsVCLibsEvidenceError("package-blockmap-missing")
    root = ElementTree.fromstring(archive.read(members["appxblockmap.xml"]))
    if root.attrib.get("HashMethod") != _HASH_METHOD:
        raise WindowsVCLibsEvidenceError("package-blockmap-hash-unsupported")
    index = {}
    for node in root:
        if node.tag.rsplit("}", 1)[-1] != "File":
            continue
        name = unquote(node.attrib.get("Name", "")).replace("\\", "/").casefold()
        if not name or name in index:
            raise WindowsVCLibsEvidenceError("package-blockmap-ambiguous")
        index[name] = node
    return index


def windows_vclibs_verified_member(archive: zipfile.ZipFile, members: dict, blockmap: dict, key: str) -> bytes:
    """Read a package member and verify its bytes against signed SHA-256 blocks."""

    if key not in members or key not in blockmap:
        raise WindowsVCLibsEvidenceError("package-member-missing")
    member, node = members[key], blockmap[key]
    if member.file_size > 64 * 1024 * 1024:
        raise WindowsVCLibsEvidenceError("package-member-too-large")
    data = archive.read(member)
    if node.attrib.get("Size") != str(len(data)):
        raise WindowsVCLibsEvidenceError("package-blockmap-size-mismatch")
    blocks = [b for b in node if b.tag.rsplit("}", 1)[-1] == "Block"]
    pieces = [data[i:i + 65536] for i in range(0, len(data), 65536)]
    if len(blocks) != len(pieces):
        raise WindowsVCLibsEvidenceError("package-blockmap-block-count-mismatch")
    for block, piece in zip(blocks, pieces):
        if block.attrib.get("Hash") != base64.b64encode(hashlib.sha256(piece).digest()).decode("ascii"):
            raise WindowsVCLibsEvidenceError("package-blockmap-hash-mismatch")
    return data


def windows_vclibs_exports(data: bytes) -> dict[str, bool]:
    """Return export names and ordinals mapped to whether they are forwarded."""

    import pefile
    pe = pefile.PE(data=data, fast_load=True)
    try:
        if pe.FILE_HEADER.Machine != 0x8664:
            raise WindowsVCLibsEvidenceError("framework-dll-architecture-mismatch")
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXPORT"]])
        export_dir = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
        if export_dir is None:
            raise WindowsVCLibsEvidenceError("framework-exports-unavailable")
        exports = {}
        for symbol in export_dir.symbols:
            if not isinstance(symbol.ordinal, int) or not 0 <= symbol.ordinal <= 65535:
                raise WindowsVCLibsEvidenceError("invalid-framework-export")
            tokens = [f"ordinal:{symbol.ordinal}"]
            if symbol.name is not None:
                name = symbol.name.decode("ascii")
                if not re.fullmatch(r"[A-Za-z0-9_?@.$-]{1,256}", name):
                    raise WindowsVCLibsEvidenceError("invalid-framework-export")
                tokens.append(name)
            for token in tokens:
                if token in exports and exports[token] != (symbol.forwarder is not None):
                    raise WindowsVCLibsEvidenceError("ambiguous-framework-export")
                exports[token] = symbol.forwarder is not None
        return exports
    finally:
        pe.close()


def windows_vclibs_probe(program_files_x86: Path, internal_dir: Path, signature_check=windows_vclibs_signature) -> dict:
    """Collect a fail-closed, path-free static import/export comparison."""

    result = {"status": "unavailable", "source_label": _SOURCE}
    try:
        sdk = windows_framework_manifest(program_files_x86)
        imports = windows_framework_pe_imports(internal_dir)
        if sdk.get("status") != "available":
            raise WindowsVCLibsEvidenceError("sdk-identity-unavailable")
        if imports.get("status") != "available":
            raise WindowsVCLibsEvidenceError("packaged-imports-unavailable")
        sdk_identity = sdk["identity"]
        package = program_files_x86 / _APPX
        if not package.is_file() or package.is_symlink():
            raise WindowsVCLibsEvidenceError("framework-package-unavailable")
        package_data = package.read_bytes()
        package_sha256 = hashlib.sha256(package_data).hexdigest()
        signature, diagnostic = signature_check(package, program_files_x86, sdk_identity["publisher"])
        result["signature_diagnostics"] = diagnostic
        if signature != "verified":
            allowed = {"signtool-unavailable", "signature-untrusted", "signer-check-unavailable",
                       "signer-publisher-mismatch", "signer-structure-invalid", "signature-check-unavailable"}
            raise WindowsVCLibsEvidenceError(signature if signature in allowed else "framework-signature-unverified")
        if hashlib.sha256(package.read_bytes()).hexdigest() != package_sha256:
            raise WindowsVCLibsEvidenceError("framework-package-changed")
        required = {}
        for file in imports["files"]:
            for item in file["imports"]:
                dll = item["dll"].lower()
                if dll.startswith("vcruntime") and dll.endswith(".dll"):
                    required.setdefault(dll, set()).update(item["symbols"])
        if not required:
            raise WindowsVCLibsEvidenceError("vcruntime-imports-unavailable")
        with zipfile.ZipFile(io.BytesIO(package_data)) as archive:
            members = windows_vclibs_members(archive)
            blockmap = windows_vclibs_blockmap(archive, members)
            manifest_data = windows_vclibs_verified_member(archive, members, blockmap, "appxmanifest.xml")
            manifest = ElementTree.fromstring(manifest_data)
            identity = manifest.find("{*}Identity")
            framework = manifest.find("{*}Properties/{*}Framework")
            if identity is None or framework is None or (framework.text or "").strip().lower() != "true":
                raise WindowsVCLibsEvidenceError("framework-identity-invalid")
            attrs = identity.attrib
            if attrs.get("Name") != sdk_identity["name"] or attrs.get("Publisher") != sdk_identity["publisher"]:
                raise WindowsVCLibsEvidenceError("framework-identity-mismatch")
            if attrs.get("ProcessorArchitecture", "").lower() != "x64":
                raise WindowsVCLibsEvidenceError("framework-architecture-mismatch")
            if windows_vclibs_version(attrs.get("Version")) < windows_vclibs_version(sdk_identity["min_version"]):
                raise WindowsVCLibsEvidenceError("framework-version-too-old")
            dlls = []
            for dll, names in sorted(required.items()):
                matches = [key for key in members if key.rsplit("/", 1)[-1] == dll]
                if len(matches) != 1:
                    raise WindowsVCLibsEvidenceError("framework-runtime-dll-missing-or-ambiguous")
                data = windows_vclibs_verified_member(archive, members, blockmap, matches[0])
                exports = windows_vclibs_exports(data)
                missing = sum(name not in exports for name in names)
                forwarded = sum(exports.get(name, False) for name in names)
                dlls.append({"dll": dll, "sha256": hashlib.sha256(data).hexdigest(), "imports": len(names),
                             "missing": missing, "forwarded": forwarded})
        result.update(status="mismatch" if any(d["missing"] or d["forwarded"] for d in dlls) else "static-export-match",
                      package_sha256=package_sha256, signature="verified", sdk_manifest_sha256=sdk["sha256"],
                      package_identity={"name": attrs["Name"], "publisher": attrs["Publisher"],
                                        "version": attrs["Version"], "architecture": attrs["ProcessorArchitecture"]},
                      dlls=dlls)
    except WindowsVCLibsEvidenceError as error:
        result["reason"] = str(error)
    except Exception:  # Unavailable APIs, malformed ZIP/XML/PE and I/O never expose host paths.
        result["reason"] = "framework-evidence-unavailable"
    return result


def windows_vclibs_main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--internal", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--emit-log", action="store_true")
    args = parser.parse_args()
    program_files = os.environ.get("ProgramFiles(x86)")
    report = windows_vclibs_probe(Path(program_files), args.internal) if program_files else {
        "status": "unavailable", "source_label": _SOURCE, "reason": "program-files-x86-unavailable",
    }
    data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode("utf-8")
    try:
        args.output.write_bytes(data)
    except OSError:
        print("VCLibs evidence output unavailable", file=sys.stderr)
        return 1
    if args.emit_log:
        for line in windows_inventory_log_lines(data):
            print(line.replace("MEDIATOVIDEO_INVENTORY_", "MEDIATOVIDEO_VCLIBS_", 1))
    print("VCLibs static export evidence status:", report["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(windows_vclibs_main())
