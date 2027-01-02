#!/usr/bin/env python3
"""Stage and pack an unsigned Windows Store MSIX with MakeAppx.

The input is the PyInstaller onedir folder produced with ``--store-managed``.
Identity values come from Partner Center and are never guessed. Staging and
static checks work on any host. Producing an `.msix` requires the Windows SDK
``MakeAppx.exe`` tool.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import unquote
from xml.etree import ElementTree
from xml.sax.saxutils import escape as xml_escape


SCRIPT_DIR = Path(__file__).resolve().parent
REPOSITORY_ROOT = SCRIPT_DIR.parents[1]
ASSETS_DIR = SCRIPT_DIR / "assets"
DEFAULT_CONFIG = SCRIPT_DIR / "partner-center.json"
DEFAULT_OUTPUT_DIR = SCRIPT_DIR / "out"
MANIFEST_TEMPLATE = SCRIPT_DIR / "AppxManifest.template.xml"

APPX_NAMESPACE = "http://schemas.microsoft.com/appx/manifest/foundation/windows10"
UAP_NAMESPACE = "http://schemas.microsoft.com/appx/manifest/uap/windows10"
RESCAP_NAMESPACE = (
    "http://schemas.microsoft.com/appx/manifest/foundation/windows10/"
    "restrictedcapabilities"
)
MARKER_PATH = "_internal/STORE-MANAGED"
VIDEO_TOOLS = ("_internal/video_tools/ffmpeg.exe", "_internal/video_tools/ffprobe.exe")
# The retail x64 framework identity and minimum version were observed in the
# Windows SDK and its signed package during the 0.5.1 QA inventory.
VCLIBS_DEPENDENCY = {
    "Name": "Microsoft.VCLibs.140.00.UWPDesktop",
    "Publisher": "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US",
    "MinVersion": "14.0.33728.0",
}
STORE_FRAMEWORK_DLLS = frozenset({"_internal/vcruntime140.dll", "_internal/vcruntime140_1.dll"})
STORE_FRAMEWORK_DLL_BASENAMES = frozenset(path.rsplit("/", 1)[-1] for path in STORE_FRAMEWORK_DLLS)
RESERVED_ROOT_NAMES = {
    "appxmanifest.xml",
    "appxblockmap.xml",
    "appxsignature.p7x",
    "[content_types].xml",
    "assets",
}

ASSET_DIMENSIONS = {
    "StoreLogo.png": (50, 50),
    "Square44x44Logo.png": (44, 44),
    "Square71x71Logo.png": (71, 71),
    "Square150x150Logo.png": (150, 150),
    "Wide310x150Logo.png": (310, 150),
    "Square310x310Logo.png": (310, 310),
}

IDENTITY_NAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{1,48})[A-Za-z0-9]$")
VERSION_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9]+){0,3}$")
LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


class PackagingError(RuntimeError):
    """Raised when a package cannot be staged, packed or inspected safely."""


@dataclass(frozen=True)
class Identity:
    """Partner Center and manifest identity values for one package."""

    identity_name: str
    publisher: str
    publisher_display_name: str
    display_name: str
    description: str
    version: str
    architecture: str
    language: str
    min_version: str
    max_version_tested: str


@dataclass(frozen=True)
class InputBundle:
    """Validated PyInstaller onedir input."""

    root: Path
    executable: str
    files: tuple[Path, ...]
    total_bytes: int


def _read_json(path: Path) -> dict[str, object]:
    """Read a JSON object with a useful error message."""

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PackagingError(f"Partner Center config does not exist: {path}") from error
    except (OSError, json.JSONDecodeError) as error:
        raise PackagingError(f"Cannot read Partner Center config {path}: {error}") from error
    if not isinstance(value, dict):
        raise PackagingError(f"Partner Center config must be a JSON object: {path}")
    return value


def repository_version(repository_root: Path = REPOSITORY_ROOT) -> str:
    """Return the application version from ``pyproject.toml``."""

    text = (repository_root / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise PackagingError("Cannot find [project] version in pyproject.toml.")
    return match.group(1)


def normalize_version(value: str | int | float) -> str:
    """Return an MSIX-compatible four-part version.

    Partner Center expects ``major.minor.build.revision``. A three-part app
    version gains revision ``0`` and a one-part version gains three zeros.
    """

    text = str(value).strip()
    if not VERSION_PATTERN.fullmatch(text):
        raise PackagingError(
            f"MSIX version {text!r} must contain one to four numeric parts."
        )
    parts = [int(part) for part in text.split(".")]
    if any(part > 65535 for part in parts):
        raise PackagingError(f"MSIX version {text!r} has a part above 65535.")
    parts.extend([0] * (4 - len(parts)))
    return ".".join(str(part) for part in parts)


def _looks_like_placeholder(value: str) -> bool:
    """Return True for obvious template values that must not be submitted."""

    upper = value.upper()
    markers = (
        "REPLACE",
        "YOUR_",
        "YOUR ",
        "<YOUR",
        "EXAMPLE",
        "CONTOSO",
        "XXXXXXXX",
        "00000000-0000-0000-0000-000000000000",
    )
    return not value.strip() or any(marker in upper for marker in markers)


def validate_identity(identity: Identity) -> list[str]:
    """Return all identity problems, or an empty list when it is usable."""

    problems: list[str] = []
    if not IDENTITY_NAME_PATTERN.fullmatch(identity.identity_name):
        problems.append(
            "Identity name must be 3-50 letters, digits, periods or hyphens and "
            "must start and end with a letter or digit."
        )
    if not identity.publisher.startswith("CN="):
        problems.append("Publisher must be the exact Partner Center value beginning with CN=.")
    elif not identity.publisher[3:].strip(" ."):
        problems.append("Publisher must contain the Partner Center value after CN=.")
    if any(char in identity.publisher for char in "<>\n\r"):
        problems.append("Publisher contains XML control characters.")
    if not identity.publisher_display_name.strip():
        problems.append("Publisher display name is required.")
    if not identity.display_name.strip():
        problems.append("Display name is required.")
    if not identity.description.strip():
        problems.append("Description is required.")
    if len(identity.description) > 2048:
        problems.append("Description must be 2048 characters or fewer.")
    if identity.architecture not in {"x64", "x86", "arm64"}:
        problems.append("Architecture must be x64, x86 or arm64.")
    if not LANGUAGE_PATTERN.fullmatch(identity.language):
        problems.append("Language must be a BCP-47 value such as en-us.")
    try:
        normalize_version(identity.min_version)
        normalize_version(identity.max_version_tested)
        normalized = normalize_version(identity.version)
        if identity.version != normalized:
            problems.append("Identity version must already use four numeric parts.")
    except PackagingError as error:
        problems.append(str(error))
    for label, value in (
        ("Identity name", identity.identity_name),
        ("Publisher", identity.publisher),
        ("Publisher display name", identity.publisher_display_name),
        ("Display name", identity.display_name),
    ):
        if _looks_like_placeholder(value):
            problems.append(
                f"{label} still looks like a placeholder. Use the exact value from "
                "Partner Center > Product identity."
            )
    return problems


def load_identity(
    config_path: Path | None = None,
    overrides: Mapping[str, object] | None = None,
    application_version: str | None = None,
) -> Identity:
    """Load, merge and validate identity values from JSON and CLI overrides."""

    config: dict[str, object] = {}
    if config_path is not None:
        config = _read_json(config_path)
    elif DEFAULT_CONFIG.is_file():
        config = _read_json(DEFAULT_CONFIG)

    values: dict[str, object] = {
        "identity_name": "",
        "publisher": "",
        "publisher_display_name": "",
        "display_name": "Mediatovideo Converter",
        "description": "Preview, trim and convert video and audio files, export still frames and animations, and join camera .media clips.",
        "version": application_version or repository_version(),
        "architecture": "x64",
        "language": "en-us",
        "min_version": "10.0.17763.0",
        "max_version_tested": "10.0.22000.0",
    }
    values.update(config)
    if overrides:
        values.update({key: value for key, value in overrides.items() if value is not None})

    text_values = {key: str(value).strip() for key, value in values.items()}
    identity = Identity(
        identity_name=text_values["identity_name"],
        publisher=text_values["publisher"],
        publisher_display_name=text_values["publisher_display_name"],
        display_name=text_values["display_name"],
        description=text_values["description"],
        version=normalize_version(text_values["version"]),
        architecture=text_values["architecture"].lower(),
        language=text_values["language"].lower(),
        min_version=normalize_version(text_values["min_version"]),
        max_version_tested=normalize_version(text_values["max_version_tested"]),
    )
    problems = validate_identity(identity)
    if problems:
        raise PackagingError("Invalid Partner Center identity:\n- " + "\n- ".join(problems))
    return identity


def _invalid_windows_path_part(part: str) -> bool:
    """Return True when a ZIP path segment is unsafe for Windows files."""

    if not part or part in {".", ".."}:
        return True
    if any(char in part for char in '<>:"|?*\x00'):
        return True
    if part.endswith((" ", ".")):
        return True
    stem = part.split(".", 1)[0].upper()
    return stem in {
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5",
        "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4",
        "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
    }


def discover_input_bundle(input_dir: Path, executable: str | None = None) -> InputBundle:
    """Validate a store-managed PyInstaller onedir folder."""

    source_root = input_dir.expanduser()
    if source_root.is_symlink() or source_root.is_junction():
        raise PackagingError("The input bundle must not be a symlink or junction.")
    root = source_root.resolve()
    if not root.is_dir():
        raise PackagingError(f"Input is not a directory: {root}")
    if not (root / MARKER_PATH).is_file():
        raise PackagingError(
            f"Missing {MARKER_PATH}. Rebuild with scripts/build_app.py --store-managed."
        )
    for relative in VIDEO_TOOLS:
        candidate = root / relative
        if not candidate.is_file() or candidate.stat().st_size == 0:
            raise PackagingError(f"Store-managed bundle is missing {relative}.")

    if executable:
        relative_executable = executable.replace("\\", "/").strip("/")
        candidate = root / relative_executable
        if not candidate.is_file():
            raise PackagingError(f"Executable does not exist in the bundle: {relative_executable}")
        if candidate.suffix.lower() != ".exe":
            raise PackagingError("The manifest executable must end with .exe.")
    else:
        candidates = sorted(
            path for path in root.iterdir()
            if path.is_file() and path.suffix.lower() == ".exe"
        )
        if len(candidates) != 1:
            names = ", ".join(path.name for path in candidates) or "none"
            raise PackagingError(
                "Expected exactly one top-level executable in the onedir bundle; "
                f"found {len(candidates)} ({names}). Pass --executable."
            )
        relative_executable = candidates[0].name

    files: list[Path] = []
    casefolded: dict[str, str] = {}
    total_bytes = 0
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink() or path.is_junction():
            raise PackagingError(f"Symlinks and junctions are not allowed in an MSIX payload: {relative}")
        if path.name.casefold() in STORE_FRAMEWORK_DLL_BASENAMES and relative.casefold() not in STORE_FRAMEWORK_DLLS:
            raise PackagingError("Private VCRUNTIME DLL is outside its expected input location.")
        if path.is_dir():
            continue
        if not path.is_file():
            raise PackagingError(f"Unsupported filesystem entry in payload: {relative}")
        if "/" not in relative and relative.casefold() in RESERVED_ROOT_NAMES:
            raise PackagingError(f"Payload conflicts with a reserved package name: {relative}")
        for part in Path(relative).parts:
            if _invalid_windows_path_part(part):
                raise PackagingError(f"Payload path cannot be represented on Windows: {relative}")
        folded = relative.casefold()
        if folded in casefolded:
            raise PackagingError(
                f"Payload has a case-insensitive collision: {casefolded[folded]} and {relative}"
            )
        casefolded[folded] = relative
        files.append(path)
        total_bytes += path.stat().st_size

    if not files:
        raise PackagingError(f"Input bundle is empty: {root}")
    return InputBundle(
        root=root,
        executable=relative_executable,
        files=tuple(files),
        total_bytes=total_bytes,
    )


def png_dimensions(path: Path) -> tuple[int, int]:
    """Return PNG width and height from its IHDR chunk."""

    with path.open("rb") as handle:
        signature = handle.read(8)
        if signature != b"\x89PNG\r\n\x1a\n":
            raise PackagingError(f"Not a PNG file: {path}")
        length = handle.read(4)
        chunk = handle.read(4)
        if length != b"\x00\x00\x00\x0d" or chunk != b"IHDR":
            raise PackagingError(f"PNG has no leading IHDR chunk: {path}")
        width, height = struct.unpack(">II", handle.read(8))
    return width, height


def validate_assets(assets_dir: Path = ASSETS_DIR) -> dict[str, tuple[int, int]]:
    """Verify required tile assets and return their dimensions."""

    dimensions: dict[str, tuple[int, int]] = {}
    for name, expected in ASSET_DIMENSIONS.items():
        path = assets_dir / name
        if not path.is_file():
            raise PackagingError(f"Missing MSIX asset: {path}")
        actual = png_dimensions(path)
        if actual != expected:
            raise PackagingError(
                f"Asset {name} is {actual[0]}x{actual[1]}; expected {expected[0]}x{expected[1]}."
            )
        dimensions[name] = actual
    icon = assets_dir / "icon.ico"
    if not icon.is_file() or icon.stat().st_size == 0:
        raise PackagingError(f"Missing Windows icon: {icon}")
    return dimensions


def render_appx_manifest(identity: Identity, executable: str) -> str:
    """Render ``AppxManifest.template.xml`` with validated identity values."""

    template = MANIFEST_TEMPLATE.read_text(encoding="utf-8")
    tokens = {
        "@@IDENTITY_NAME@@": identity.identity_name,
        "@@PUBLISHER@@": identity.publisher,
        "@@VERSION@@": identity.version,
        "@@ARCHITECTURE@@": identity.architecture,
        "@@DISPLAY_NAME@@": identity.display_name,
        "@@PUBLISHER_DISPLAY_NAME@@": identity.publisher_display_name,
        "@@DESCRIPTION@@": identity.description,
        "@@EXECUTABLE@@": executable.replace("/", "\\"),
        "@@LANGUAGE@@": identity.language,
        "@@MIN_VERSION@@": identity.min_version,
        "@@MAX_VERSION_TESTED@@": identity.max_version_tested,
        "@@VCLIBS_NAME@@": VCLIBS_DEPENDENCY["Name"],
        "@@VCLIBS_PUBLISHER@@": VCLIBS_DEPENDENCY["Publisher"],
        "@@VCLIBS_MIN_VERSION@@": VCLIBS_DEPENDENCY["MinVersion"],
    }
    attr_escapes = {'"': "&quot;"}
    for token, value in tokens.items():
        template = template.replace(token, xml_escape(value, attr_escapes))
    if "@@" in template:
        raise PackagingError("AppxManifest template still contains an unresolved token.")
    return template


def create_staging(
    bundle: InputBundle,
    identity: Identity,
    staging: Path,
    assets_dir: Path = ASSETS_DIR,
) -> dict[str, tuple[int, int]]:
    """Create the package folder with payload, manifest and tile assets."""

    if identity.architecture != "x64":
        raise PackagingError("The VCLibs framework staging policy is verified only for x64.")
    # Snapshot and validate the exact expected inputs before touching staging.
    omitted = {p.relative_to(bundle.root).as_posix().casefold(): p for p in bundle.files
               if p.relative_to(bundle.root).as_posix().casefold() in STORE_FRAMEWORK_DLLS}
    if set(omitted) != STORE_FRAMEWORK_DLLS:
        raise PackagingError("The store bundle must contain both expected VCRUNTIME DLLs.")
    for path in omitted.values():
        if path.is_symlink() or path.is_junction() or not path.is_file() or path.stat().st_size == 0:
            raise PackagingError("An expected VCRUNTIME DLL is missing, unsafe or empty.")

    if staging.is_symlink() or staging.is_junction():
        raise PackagingError("The staging directory must not be a symlink or junction.")
    staging = staging.resolve()
    source_root = bundle.root.resolve()
    if staging == source_root or staging.is_relative_to(source_root) or source_root.is_relative_to(staging):
        raise PackagingError("The staging directory must not overlap the input bundle.")
    if staging.exists():
        marker = staging.parent / (staging.name + ".owned-by-build-msix")
        if not marker.is_file():
            raise PackagingError(
                f"Refusing to replace existing staging folder without ownership marker: {staging}"
            )
        shutil.rmtree(staging)
        marker.unlink()
    staging.mkdir(parents=True)
    (staging.parent / (staging.name + ".owned-by-build-msix")).write_text(
        "Created by packaging/windows/build_msix.py\n", encoding="utf-8"
    )

    for source in bundle.files:
        relative = source.relative_to(bundle.root)
        if relative.as_posix().casefold() in STORE_FRAMEWORK_DLLS:
            continue
        destination = staging / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    assets_target = staging / "Assets"
    assets_target.mkdir()
    dimensions = validate_assets(assets_dir)
    for name in (*ASSET_DIMENSIONS, "icon.ico"):
        shutil.copy2(assets_dir / name, assets_target / name)
    (staging / "AppxManifest.xml").write_text(
        render_appx_manifest(identity, bundle.executable), encoding="utf-8"
    )
    return dimensions


def _manifest_checks(
    manifest_bytes: bytes,
    expected: Identity | None,
    existing_names: set[str],
) -> tuple[list[str], list[str]]:
    """Check the manifest identity and every referenced payload path.

    This is an XML and relative-path check. It deliberately does not attempt to
    reimplement MakeAppx's block-map or content-type validation.
    """

    problems: list[str] = []
    checks: list[str] = []
    try:
        root = ElementTree.fromstring(manifest_bytes)
    except ElementTree.ParseError as error:
        return [f"Invalid AppxManifest.xml: {error}"], checks
    if root.tag != f"{{{APPX_NAMESPACE}}}Package":
        problems.append("AppxManifest.xml is not a Windows 10 Package element.")
    identity = root.find(f"{{{APPX_NAMESPACE}}}Identity")
    if identity is None:
        problems.append("AppxManifest.xml has no Identity element.")
    else:
        checks.append("manifest identity")
        if identity.get("ProcessorArchitecture") != "x64":
            problems.append("Manifest must use the verified x64 architecture.")
        if expected is not None:
            wanted = {
                "Name": expected.identity_name,
                "Publisher": expected.publisher,
                "Version": expected.version,
                "ProcessorArchitecture": expected.architecture,
            }
            for attribute, value in wanted.items():
                if identity.get(attribute) != value:
                    problems.append(
                        f"Manifest {attribute}={identity.get(attribute)!r} does not "
                        f"match expected {value!r}."
                    )

    dependencies = root.findall(f"{{{APPX_NAMESPACE}}}Dependencies/{{{APPX_NAMESPACE}}}PackageDependency")
    framework = [item for item in dependencies if item.get("Name") == VCLIBS_DEPENDENCY["Name"]]
    if len(framework) != 1 or framework[0].attrib != VCLIBS_DEPENDENCY:
        problems.append("Manifest must declare the observed retail VCLibs framework identity and minimum version exactly once.")
    else:
        checks.append("retail VCLibs framework dependency")

    logo = root.find(f"{{{APPX_NAMESPACE}}}Properties/{{{APPX_NAMESPACE}}}Logo")
    references: list[tuple[str, str]] = []
    if logo is not None and logo.text:
        references.append(("Properties/Logo", logo.text.strip()))
    application = root.find(
        f"{{{APPX_NAMESPACE}}}Applications/{{{APPX_NAMESPACE}}}Application"
    )
    if application is None:
        problems.append("AppxManifest.xml has no Application element.")
    else:
        executable = (application.get("Executable") or "").replace("\\", "/")
        if executable not in existing_names:
            problems.append(f"Manifest executable is missing from payload: {executable}")
        if application.get("EntryPoint") != "Windows.FullTrustApplication":
            problems.append("Application must use Windows.FullTrustApplication.")
        checks.append("full-trust executable")
        visuals = application.find(f"{{{UAP_NAMESPACE}}}VisualElements")
        if visuals is None:
            problems.append("Application has no uap:VisualElements.")
        else:
            for attribute in ("Square150x150Logo", "Square44x44Logo"):
                value = visuals.get(attribute)
                if value:
                    references.append((f"VisualElements/{attribute}", value))
            tile = visuals.find(f"{{{UAP_NAMESPACE}}}DefaultTile")
            if tile is not None:
                for attribute in ("Wide310x150Logo", "Square310x310Logo"):
                    value = tile.get(attribute)
                    if value:
                        references.append((f"DefaultTile/{attribute}", value))
    for label, reference in references:
        relative = reference.replace("\\", "/").lstrip("/")
        if relative not in existing_names:
            problems.append(f"Manifest {label} asset is missing: {reference}")
    capability = root.find(
        f"{{{APPX_NAMESPACE}}}Capabilities/{{{RESCAP_NAMESPACE}}}Capability"
    )
    if capability is None or capability.get("Name") != "runFullTrust":
        problems.append("AppxManifest.xml must declare rescap:runFullTrust.")
    else:
        checks.append("runFullTrust capability")
    return problems, checks


def verify_staging(staging: Path, expected: Identity | None = None) -> dict[str, object]:
    """Statically check the manifest and staged payload before packing."""

    if staging.is_symlink() or staging.is_junction():
        raise PackagingError("The staging directory must not be a symlink or junction.")
    staging = staging.resolve()
    problems: list[str] = []
    checks: list[str] = []
    for path in staging.rglob("*"):
        if path.is_symlink() or path.is_junction():
            problems.append("Staging must not contain symlinks or junctions.")
        if path.name.casefold() in STORE_FRAMEWORK_DLL_BASENAMES:
            problems.append("Staging must not contain private VCRUNTIME framework DLLs.")
    if not (staging / MARKER_PATH).is_file():
        problems.append(f"Staging is missing {MARKER_PATH}.")
    else:
        checks.append("store-managed marker")
    tools_ok = True
    for relative in VIDEO_TOOLS:
        if not (staging / relative).is_file():
            problems.append(f"Staging is missing {relative}.")
            tools_ok = False
    if tools_ok:
        checks.append("bundled video tools")
    for name, dimensions in ASSET_DIMENSIONS.items():
        path = staging / "Assets" / name
        if not path.is_file():
            problems.append(f"Staging is missing Assets/{name}.")
        elif png_dimensions(path) != dimensions:
            problems.append(f"Staging asset has the wrong size: Assets/{name}")
    checks.append("tile assets")
    manifest_path = staging / "AppxManifest.xml"
    if not manifest_path.is_file():
        problems.append("Staging is missing AppxManifest.xml.")
    else:
        names = {
            path.relative_to(staging).as_posix()
            for path in staging.rglob("*")
            if path.is_file()
        }
        manifest_problems, manifest_checks = _manifest_checks(
            manifest_path.read_bytes(), expected, names
        )
        problems.extend(manifest_problems)
        checks.extend(manifest_checks)
    if problems:
        raise PackagingError("Staging verification failed:\n- " + "\n- ".join(problems))
    return {"status": "passed", "checks": checks}


def discover_makeappx(explicit: Path | None = None) -> Path | None:
    """Return MakeAppx.exe from an explicit path, PATH or Windows SDK."""

    if explicit is not None:
        path = explicit.expanduser().resolve()
        if not path.is_file():
            raise PackagingError(f"MakeAppx.exe does not exist: {path}")
        return path
    found = shutil.which("makeappx")
    if found:
        return Path(found)
    if os.name == "nt":
        roots = [
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        ]
        candidates: list[Path] = []
        for root in roots:
            candidates.extend(root.glob(r"Windows Kits\10\bin\*\x64\makeappx.exe"))
            candidates.extend(root.glob(r"Windows Kits\10\bin\*\x86\makeappx.exe"))
        if candidates:
            return sorted(candidates, key=lambda path: path.parent.parent.name, reverse=True)[0]
    return None


def makeappx_pack_command(staging: Path, output: Path, makeappx: Path) -> list[str]:
    """Return the exact unsigned MakeAppx pack command."""

    return [
        str(makeappx),
        "pack",
        "/d",
        str(staging),
        "/p",
        str(output),
        "/h",
        "SHA256",
        "/o",
    ]


def pack_with_makeappx(staging: Path, output: Path, makeappx: Path) -> list[str]:
    """Run MakeAppx and return the command used."""

    command = makeappx_pack_command(staging, output, makeappx)
    if output.exists():
        output.unlink()
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    if completed.returncode != 0:
        detail = (completed.stdout + "\n" + completed.stderr).strip()
        raise PackagingError(f"MakeAppx failed with exit code {completed.returncode}:\n{detail}")
    return command


def inspect_package(package: Path, expected: Identity | None = None) -> dict[str, object]:
    """Check MakeAppx output contains the expected unsigned manifest and payload."""

    package = package.expanduser().resolve()
    if not package.is_file() or package.stat().st_size == 0:
        raise PackagingError(f"MakeAppx did not produce a package: {package}")
    try:
        archive = zipfile.ZipFile(package)
    except (OSError, zipfile.BadZipFile) as error:
        raise PackagingError(f"Not a ZIP/MSIX container: {package}: {error}") from error
    with archive:
        names: set[str] = set()
        stored_names: dict[str, str] = {}
        for name in archive.namelist():
            relative = unquote(name).replace("\\", "/")
            folded = relative.casefold()
            if folded in stored_names:
                raise PackagingError("Package has duplicate or case-colliding paths.")
            stored_names[folded] = name
            names.add(relative)
        problems: list[str] = []
        if "AppxManifest.xml" not in names:
            problems.append("Package is missing AppxManifest.xml.")
        if "AppxSignature.p7x" in names:
            problems.append("Package is signed; this helper promises unsigned output.")
        if MARKER_PATH not in names:
            problems.append(f"Package is missing {MARKER_PATH}.")
        for relative in VIDEO_TOOLS:
            if relative not in names:
                problems.append(f"Package is missing {relative}.")
        if any(name.rstrip("/").rsplit("/", 1)[-1] in STORE_FRAMEWORK_DLL_BASENAMES for name in stored_names):
            problems.append("Package must not contain private VCRUNTIME framework DLLs.")
        if "AppxManifest.xml" in names:
            manifest_problems, _ = _manifest_checks(
                archive.read(stored_names["appxmanifest.xml"]), expected, names
            )
            problems.extend(manifest_problems)
        if problems:
            raise PackagingError("Package inspection failed:\n- " + "\n- ".join(problems))
        return {
            "status": "passed",
            "entry_count": len(names),
            "unsigned": "AppxSignature.p7x" not in names,
        }


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_package(
    input_dir: Path,
    identity: Identity,
    output: Path | None = None,
    stage_only: bool = False,
    makeappx: Path | None = None,
    overwrite: bool = False,
    assets_dir: Path = ASSETS_DIR,
) -> dict[str, object]:
    """Stage the payload and optionally pack it with MakeAppx."""

    bundle = discover_input_bundle(input_dir)
    output = (output or DEFAULT_OUTPUT_DIR / _default_output_name(identity)).expanduser().resolve()
    if output.suffix.lower() != ".msix":
        raise PackagingError(f"Output must end with .msix: {output}")
    if output.is_relative_to(bundle.root):
        raise PackagingError(f"Output must be outside the input onedir folder: {output}")
    if not stage_only and output.exists() and not overwrite:
        raise PackagingError(f"Output exists; pass --overwrite to replace it: {output}")
    staging = output.parent / (output.stem + ".staging")
    dimensions = create_staging(bundle, identity, staging, assets_dir)
    verification = verify_staging(staging, identity)

    command: list[str] | None = None
    artifact: dict[str, object] | None = None
    package_inspection: dict[str, object] | None = None
    tool = discover_makeappx(makeappx)
    if stage_only:
        command = makeappx_pack_command(staging, output, tool or Path("makeappx.exe"))
    else:
        if tool is None:
            raise PackagingError(
                "MakeAppx.exe was not found. Install the Windows SDK or use --stage-only "
                "to create and statically check the submission staging folder."
            )
        command = pack_with_makeappx(staging, output, tool)
        package_inspection = inspect_package(output, identity)
        artifact = {
            "path": str(output),
            "size": output.stat().st_size,
            "sha256": sha256_file(output),
            "signed": False,
        }
    report: dict[str, object] = {
        "schema": 1,
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "mode": "stage-only" if stage_only else "makeappx",
        "application": {
            "display_name": identity.display_name,
            "version": identity.version,
            "architecture": identity.architecture,
        },
        "identity": asdict(identity),
        "input": {
            "path": str(bundle.root),
            "executable": bundle.executable,
            "file_count": len(bundle.files),
            "uncompressed_bytes": bundle.total_bytes,
            "store_managed_marker": MARKER_PATH,
        },
        "assets": {
            name: {"width": size[0], "height": size[1]}
            for name, size in dimensions.items()
        },
        "staging": {
            "path": str(staging),
            "file_count": sum(1 for path in staging.rglob("*") if path.is_file()),
        },
        "artifact": artifact,
        "makeappx_command": command,
        "makeappx_command_line": subprocess.list2cmdline(command) if command else None,
        "makeappx_executed": not stage_only,
        "verification": verification,
        "package_inspection": package_inspection,
        "submission": {
            "identity_source": "Partner Center Product identity",
            "note": "Upload the unsigned .msix; Microsoft Store applies the distribution signature.",
        },
    }
    report_path = (
        staging.parent / (staging.name + ".manifest.json")
        if stage_only
        else output.with_suffix(output.suffix + ".manifest.json")
    )
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["manifest_path"] = str(report_path)
    return report


def _default_output_name(identity: Identity) -> str:
    """Return a stable artifact name without trusting identity punctuation."""

    safe_name = re.sub(r"[^A-Za-z0-9]+", "", identity.identity_name) or "MediatovideoConverter"
    return f"{safe_name}_{identity.version}_{identity.architecture}.msix"


def _add_identity_arguments(parser: argparse.ArgumentParser) -> None:
    """Register Partner Center identity overrides."""

    parser.add_argument("--config", type=Path, default=None, help="Partner Center JSON file.")
    parser.add_argument("--identity-name", default=None, help="Partner Center package identity name.")
    parser.add_argument("--publisher", default=None, help="Partner Center publisher, beginning CN=.")
    parser.add_argument("--publisher-display-name", default=None)
    parser.add_argument("--display-name", default=None)
    parser.add_argument("--description", default=None)
    parser.add_argument("--version", default=None, help="Application version, converted to four parts.")
    parser.add_argument("--architecture", default=None, choices=("x64", "x86", "arm64"))
    parser.add_argument("--language", default=None)
    parser.add_argument("--min-version", default=None)
    parser.add_argument("--max-version-tested", default=None)


def _identity_from_arguments(arguments: argparse.Namespace) -> Identity:
    """Build identity values from parsed command-line arguments."""

    overrides = {
        "identity_name": arguments.identity_name,
        "publisher": arguments.publisher,
        "publisher_display_name": arguments.publisher_display_name,
        "display_name": arguments.display_name,
        "description": arguments.description,
        "version": arguments.version,
        "architecture": arguments.architecture,
        "language": arguments.language,
        "min_version": arguments.min_version,
        "max_version_tested": arguments.max_version_tested,
    }
    return load_identity(
        arguments.config,
        overrides,
        application_version=repository_version(),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command-line helper."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?", default="build", help=argparse.SUPPRESS)
    parser.add_argument("--input", type=Path, required=True, help="PyInstaller onedir folder.")
    parser.add_argument("--output", type=Path, default=None, help="Output .msix path.")
    parser.add_argument(
        "--stage-only",
        action="store_true",
        help="Create and statically check staging without MakeAppx.",
    )
    parser.add_argument("--makeappx", type=Path, default=None, help="Explicit MakeAppx.exe path.")
    parser.add_argument("--overwrite", action="store_true")
    _add_identity_arguments(parser)
    arguments = parser.parse_args(argv)
    try:
        identity = _identity_from_arguments(arguments)
        report = build_package(
            arguments.input,
            identity,
            arguments.output,
            stage_only=arguments.stage_only,
            makeappx=arguments.makeappx,
            overwrite=arguments.overwrite,
        )
        print(f"Staging: {report['staging']['path']}")
        print(f"Manifest: {report['manifest_path']}")
        if report["artifact"] is None:
            print(f"Pack command: {report['makeappx_command_line']}")
            print(f"Verification: {report['verification']['status']}")
            return 0
        print(f"MSIX: {report['artifact']['path']}")
        print(f"SHA-256: {report['artifact']['sha256']}")
        print(f"MakeAppx: {report['makeappx_command_line']}")
        print(f"Verification: {report['verification']['status']}")
        return 0
    except PackagingError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
