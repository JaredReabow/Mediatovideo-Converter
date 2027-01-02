"""Build the self-contained Mediatovideo Converter bundle.

The old helper built a one-file executable without FFmpeg or FFprobe, so the
frozen app used whatever was installed on the machine. This tool builds a
native onedir bundle that carries its own Python, Tk, FFmpeg and FFprobe,
records the versions and hashes it packaged, and refuses to build when the
runtime or the tools cannot be verified. Version and capability policy lives in
``mediatovideo_converter.converter``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from mediatovideo_converter import __version__ as APPLICATION_VERSION
from mediatovideo_converter.distribution import STORE_MARKER
from mediatovideo_converter.converter import (
    FFmpegCompatibilityError,
    FFmpegNotFoundError,
    converter_bundled_tools_dirname,
    converter_find_tools,
    converter_minimum_versions,
    converter_verify_tools,
)

DEFAULT_APPLICATION_NAME = "Mediatovideo Converter"
MACOS_BUNDLE_IDENTIFIER = "com.jaredreabow.mediatovideo-converter"
NOTICES_NAME = "THIRD-PARTY-NOTICES.txt"
RUNTIME_NOTICES_NAME = "RUNTIME-NOTICES.txt"
# Names recorded in the Windows 0.5.1 QA SDK inventory. Keep this explicit so
# a new bundled API-set or UCRT file requires review before a store build.
WINDOWS_STORE_SYSTEM_DLLS = frozenset({
    'api-ms-win-core-console-l1-1-0.dll',
    'api-ms-win-core-datetime-l1-1-0.dll',
    'api-ms-win-core-debug-l1-1-0.dll',
    'api-ms-win-core-errorhandling-l1-1-0.dll',
    'api-ms-win-core-fibers-l1-1-0.dll',
    'api-ms-win-core-fibers-l1-1-1.dll',
    'api-ms-win-core-file-l1-1-0.dll',
    'api-ms-win-core-file-l1-2-0.dll',
    'api-ms-win-core-file-l2-1-0.dll',
    'api-ms-win-core-handle-l1-1-0.dll',
    'api-ms-win-core-heap-l1-1-0.dll',
    'api-ms-win-core-interlocked-l1-1-0.dll',
    'api-ms-win-core-kernel32-legacy-l1-1-1.dll',
    'api-ms-win-core-libraryloader-l1-1-0.dll',
    'api-ms-win-core-localization-l1-2-0.dll',
    'api-ms-win-core-memory-l1-1-0.dll',
    'api-ms-win-core-namedpipe-l1-1-0.dll',
    'api-ms-win-core-processenvironment-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-0.dll',
    'api-ms-win-core-processthreads-l1-1-1.dll',
    'api-ms-win-core-profile-l1-1-0.dll',
    'api-ms-win-core-rtlsupport-l1-1-0.dll',
    'api-ms-win-core-string-l1-1-0.dll',
    'api-ms-win-core-synch-l1-1-0.dll',
    'api-ms-win-core-synch-l1-2-0.dll',
    'api-ms-win-core-sysinfo-l1-1-0.dll',
    'api-ms-win-core-sysinfo-l1-2-0.dll',
    'api-ms-win-core-timezone-l1-1-0.dll',
    'api-ms-win-core-util-l1-1-0.dll',
    'api-ms-win-crt-conio-l1-1-0.dll',
    'api-ms-win-crt-convert-l1-1-0.dll',
    'api-ms-win-crt-environment-l1-1-0.dll',
    'api-ms-win-crt-filesystem-l1-1-0.dll',
    'api-ms-win-crt-heap-l1-1-0.dll',
    'api-ms-win-crt-locale-l1-1-0.dll',
    'api-ms-win-crt-math-l1-1-0.dll',
    'api-ms-win-crt-private-l1-1-0.dll',
    'api-ms-win-crt-process-l1-1-0.dll',
    'api-ms-win-crt-runtime-l1-1-0.dll',
    'api-ms-win-crt-stdio-l1-1-0.dll',
    'api-ms-win-crt-string-l1-1-0.dll',
    'api-ms-win-crt-time-l1-1-0.dll',
    'api-ms-win-crt-utility-l1-1-0.dll',
    'ucrtbase.dll',
})
ToolRunner = Callable[[Sequence[str]], tuple[int, str]]


class BuildError(RuntimeError):
    """Raised when the bundle cannot be produced or verified safely."""


def build_app_read_runtime_notices(path: Path) -> bytes:
    """Read an explicitly selected notice file before producing a bundle.

    The caller must match the notice file to the actual packaged runtime.
    """

    try:
        contents = path.read_bytes()
        contents.decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise BuildError(f"Cannot read runtime notices from {path}: {error}") from error
    if not contents.strip():
        raise BuildError(f"Runtime notices are empty: {path}")
    return contents


def build_app_stage_runtime_notices(documents_dir: Path, contents: bytes) -> str:
    """Stage the caller-selected notices alongside the other bundle documents."""

    (documents_dir / RUNTIME_NOTICES_NAME).write_bytes(contents)
    return RUNTIME_NOTICES_NAME


def build_app_pyinstaller_command(
    application_name: str,
    entry_point: Path,
    binaries: Sequence[tuple[Path, str]],
    dist_dir: Path,
    work_dir: Path,
    platform_name: str | None = None,
) -> list[str]:
    """Return the PyInstaller command for the native onedir bundle.

    ``--onedir`` with ``--windowed`` produces a macOS ``.app`` and a Windows
    folder with an ``.exe``. PyInstaller's tkinter hook collects Tk, and its
    binary analysis follows the linked libraries of each ``--add-binary``
    entry, so FFmpeg's own dependencies are bundled too.
    """

    host_platform = platform_name or sys.platform
    separator = ";" if host_platform == "win32" else ":"
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--noupx",
        "--name",
        application_name,
        "--paths",
        str(REPOSITORY_ROOT),
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(work_dir / "spec"),
    ]
    if host_platform == "darwin":
        command.extend(["--osx-bundle-identifier", MACOS_BUNDLE_IDENTIFIER])
    for source, destination in binaries:
        command.extend(["--add-binary", f"{source}{separator}{destination}"])
    command.append(str(entry_point))
    return command


def build_app_embedded_tools_root(
    dist_dir: Path, application_name: str, platform_name: str | None = None
) -> Path:
    """Return the packaged ``video_tools`` folder inside the built bundle."""

    if (platform_name or sys.platform) == "darwin":
        frameworks = dist_dir / f"{application_name}.app" / "Contents" / "Frameworks"
        return frameworks / converter_bundled_tools_dirname()
    return (
        dist_dir / application_name / "_internal" / converter_bundled_tools_dirname()
    )


def build_app_verify_embedded_tools(tools_root: Path, hashes: dict[str, str]) -> list[str]:
    """Return the problems that make the packaged video tools unusable."""

    problems: list[str] = []
    suffix = ".exe" if sys.platform == "win32" else ""
    for name in ("ffmpeg", "ffprobe"):
        candidate = tools_root / f"{name}{suffix}"
        if not candidate.is_file() or candidate.stat().st_size == 0:
            problems.append(f"missing packaged tool: {candidate}")

    return problems


def build_app_omit_windows_store_system_dlls(
    internal_dir: Path, store_managed: bool, platform_name: str | None = None
) -> list[str]:
    """Remove inventoried OS-provided DLLs only from Windows Store bundles.

    Validate the complete candidate set before removing anything. An unfamiliar
    API-set or UCRT name (or a copy outside the expected root) needs review.
    """

    if not store_managed or (platform_name or sys.platform) != "win32":
        return []
    if not internal_dir.is_dir() or internal_dir.is_symlink() or internal_dir.is_junction():
        raise BuildError("Missing or unsafe Windows bundle _internal directory")
    candidates = []
    for path in internal_dir.rglob("*"):
        name = path.name.casefold()
        if not (name.endswith(".dll") and (
            name.startswith(("api-ms-win-", "ext-ms-win-", "ucrtbase"))
        )):
            continue
        if path.parent != internal_dir or name not in WINDOWS_STORE_SYSTEM_DLLS:
            raise BuildError(f"Unexpected Windows system DLL; review required: {path.relative_to(internal_dir)}")
        if path.is_symlink() or not path.is_file():
            raise BuildError(f"Unsafe Windows system DLL: {path.relative_to(internal_dir)}")
        candidates.append(path)
    for path in candidates:
        path.unlink()
    return sorted(path.name for path in candidates)


def build_app_runtime_preflight() -> dict[str, object]:
    """Run the runtime module's check, or refuse to build.

    The runtime module owns the Python and Tk policy. A bundle must not be
    produced when that check is unavailable or fails.
    """

    try:
        from mediatovideo_converter.runtime import runtime_check
    except ImportError as error:
        raise BuildError(
            "The runtime module (mediatovideo_converter.runtime) is not available, "
            f"so the frozen runtime cannot be checked. Import error: {error}"
        ) from error
    report = runtime_check()
    return report if isinstance(report, dict) else {"detail": str(report)}


def build_app_notices(
    tools_report: dict[str, object], provider: str, license_path: Path | None
) -> str:
    """Return the third-party notice shipped inside the bundle.

    The FFmpeg licence is derived from the tools' own build configuration
    rather than assumed, because FFmpeg builds ship under different licences
    depending on their configure flags.
    """

    tools = tools_report.get("tools") or {}
    tools = tools if isinstance(tools, dict) else {}
    ffmpeg_entry = tools.get("ffmpeg") if isinstance(tools.get("ffmpeg"), dict) else {}
    lines = ["THIRD-PARTY NOTICES", "===================", "",
             "The packaged application includes FFmpeg and FFprobe.", ""]
    for name in ("ffmpeg", "ffprobe"):
        entry = tools.get(name) if isinstance(tools.get(name), dict) else {}
        lines.append(f"{name}: {entry.get('banner') or 'version banner unavailable'}")
    configuration = str(ffmpeg_entry.get("configuration") or "")
    lines.extend(
        [
            f"build configuration: {configuration or 'not reported by this build'}",
            f"licence flags detected in that configuration: gpl={_flag(configuration, 'gpl')} "
            f"version3={_flag(configuration, 'version3')} nonfree={_flag(configuration, 'nonfree')}",
            "licence: not assumed here; FFmpeg is distributed under the licence its "
            "build configuration selects.",
            "project home: https://ffmpeg.org/",
            f"provider: {provider}",
        ]
    )
    version = str(ffmpeg_entry.get("version") or "")
    if version:
        # Some official releases omit .0 in their source filename. Mirror
        # the upstream banner rather than the normalized compatibility tuple.
        token = str(ffmpeg_entry.get("banner") or "").split()
        upstream = token[2].split("-")[0] if len(token) >= 3 and token[1] == "version" else version
        if not upstream.replace(".", "").isdecimal():
            upstream = version
        lines.append(f"upstream source: https://ffmpeg.org/releases/ffmpeg-{upstream}.tar.xz")
        if provider == "Store package":
            lines.append("Matching media tools, licences and build instructions are available at "
                         "https://github.com/JaredReabow/Mediatovideo-Converter/releases/tag/"
                         f"v{APPLICATION_VERSION}-support-files")
    if license_path is not None:
        lines.append("Provider licences are included in FFMPEG-LICENSE.txt.")
    else:
        lines.append("no provider licence file supplied; pass --ffmpeg-license when available")
    lines.append("")
    return "\n".join(lines)


def _flag(configuration: str, name: str) -> bool:
    """Return True when a configure flag such as ``gpl`` is present."""

    return f"--enable-{name}" in configuration


def build_app_manifest(
    application_name: str,
    output_kind: str,
    output_path: Path,
    tools_report: dict[str, object],
    hashes: dict[str, str],
    license_name: str | None,
    generated_utc: str,
) -> dict[str, object]:
    """Return the provenance manifest written beside and inside the bundle."""

    tools = tools_report.get("tools") or {}
    tools = tools if isinstance(tools, dict) else {}
    return {
        "application": {
            "name": application_name,
            "version": APPLICATION_VERSION,
            "entry_point": "run_app.py",
        },
        "build": {
            "generated_utc": generated_utc,
            "platform": sys.platform,
            "machine": platform.machine(),
            "python": platform.python_version(),
            "python_executable": sys.executable,
            "pyinstaller": _package_version("pyinstaller"),
            "tk": _tk_version(),
        },
        "output": {"kind": output_kind, "name": output_path.name, "path": str(output_path)},
        "policy": {
            "bundled_tools_dirname": converter_bundled_tools_dirname(),
            "minimum_versions": converter_minimum_versions(),
        },
        "tools": tools,
        "hashes": hashes,
        "licenses": {
            "third_party_notices": NOTICES_NAME,
            "project_license": license_name,
        },
        "verification": {
            "frozen_self_test": ["<bundle executable>", "--self-test", "--self-test-report", "selftest.json"],
            "run_with_cleared_path": True,
        },
    }


def build_app_sha256(path: Path) -> str:
    """Return the SHA-256 digest of one file."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_app_dialog_helper(output_path: Path) -> Path:
    """Compile and sign the independent macOS startup reporter.

    The runtime module owns the constant argv-only dialog source and helper
    name. A foreground applet has a stable LaunchServices identity, so failures
    and the repair button remain usable when Tk cannot start.
    """
    from mediatovideo_converter.runtime import (
        runtime_dialog_helper_name,
        runtime_dialog_helper_source,
    )

    helper = output_path / "Contents" / "Frameworks" / runtime_dialog_helper_name()
    compiled = subprocess.run([
        "/usr/bin/osacompile", "-o", str(helper), "-e", runtime_dialog_helper_source(),
    ], check=False, capture_output=True, text=True, timeout=60)
    if compiled.returncode != 0:
        raise BuildError(f"Startup reporter compilation failed: {compiled.stderr.strip()}")
    plist = helper / "Contents" / "Info.plist"
    with plist.open("rb") as stream:
        info = plistlib.load(stream)
    info.update(CFBundleIdentifier=MACOS_BUNDLE_IDENTIFIER + ".startup-reporter",
                CFBundleName="Mediatovideo Startup Reporter",
                CFBundleDisplayName="Mediatovideo Startup Reporter")
    info.pop("LSUIElement", None)
    with plist.open("wb") as stream:
        plistlib.dump(info, stream)
    signed = subprocess.run([
        "/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(helper),
    ], check=False, capture_output=True, text=True, timeout=60)
    if signed.returncode != 0:
        raise BuildError(f"Startup reporter signing failed: {signed.stderr.strip()}")
    return helper


def _package_version(name: str) -> str | None:
    """Return an installed distribution version, or None."""

    try:
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version(name)
        except PackageNotFoundError:
            return None
    except Exception:  # noqa: BLE001 - metadata must never break a build
        return None


def _tk_version() -> str | None:
    """Return the Tk version PyInstaller will collect, when available."""

    try:
        import tkinter
    except Exception:  # noqa: BLE001 - a build host may lack Tk
        return None
    return str(tkinter.TkVersion)


def _build_app_provider(ffmpeg_bin: Path | None, ffmpeg: str) -> str:
    """Describe where the packaged tools came from without guessing."""

    if ffmpeg_bin is not None:
        return f"--ffmpeg-bin {ffmpeg_bin}"
    if str(ffmpeg).startswith("/opt/homebrew/"):
        return "Homebrew (Apple Silicon prefix)"
    if str(ffmpeg).startswith("/usr/local/"):
        return "Homebrew (Intel prefix)"
    return f"PATH ({ffmpeg})"


def build_app_main(
    argv: Sequence[str] | None = None,
    preflight: Callable[[], dict[str, object]] | None = None,
    runner: ToolRunner | None = None,
) -> int:
    """Build, describe, and verify the native bundle; return an exit code."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default=DEFAULT_APPLICATION_NAME)
    parser.add_argument("--store-managed", action="store_true",
                        help="Disable in-app repair and external video tools for store distribution.")
    parser.add_argument("--output-dir", type=Path, default=REPOSITORY_ROOT / "dist")
    parser.add_argument("--work-dir", type=Path, default=REPOSITORY_ROOT / "build")
    parser.add_argument(
        "--ffmpeg-bin",
        type=Path,
        default=None,
        help="Folder containing both ffmpeg and ffprobe to package.",
    )
    parser.add_argument(
        "--ffmpeg-license",
        type=Path,
        default=None,
        help="Provider licence file to copy into the bundle.",
    )
    parser.add_argument(
        "--runtime-notices",
        type=Path,
        default=None,
        help="Optional UTF-8 runtime notice file matched to the packaged components.",
    )
    arguments = parser.parse_args(argv)
    if arguments.store_managed and not (
        arguments.ffmpeg_license and arguments.ffmpeg_license.is_file()
    ):
        parser.error("--store-managed requires --ffmpeg-license with the provider's licence file.")
    runtime_notices = None
    if arguments.runtime_notices is not None:
        try:
            runtime_notices = build_app_read_runtime_notices(arguments.runtime_notices)
        except BuildError as error:
            parser.error(str(error))
    generated_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    try:
        runtime_report = (preflight or build_app_runtime_preflight)()
    except Exception as error:  # noqa: BLE001 - every preflight failure is fatal
        print(
            "BUILD REFUSED\n=============\n"
            "Stage: Checking the frozen runtime\n"
            f"Problem: {error}\n"
            "What to do: fix the runtime problem first; a bundle is not produced "
            "when the runtime check cannot run.",
            file=sys.stderr,
        )
        return 1

    try:
        ffmpeg, ffprobe = converter_find_tools(arguments.ffmpeg_bin)
        tools_report = converter_verify_tools(
            ffmpeg, ffprobe, runner=runner,
            macos_store=sys.platform == "darwin" and arguments.store_managed,
        )
    except (FFmpegNotFoundError, FFmpegCompatibilityError) as error:
        print(
            f"{error}\n\nPass --ffmpeg-bin with a folder containing both tools.",
            file=sys.stderr,
        )
        return 1

    hashes = {
        "ffmpeg": build_app_sha256(Path(ffmpeg)),
        "ffprobe": build_app_sha256(Path(ffprobe)),
    }
    dist_dir = arguments.output_dir.resolve()
    command = build_app_pyinstaller_command(
        arguments.name,
        REPOSITORY_ROOT / "run_app.py",
        ((Path(ffmpeg), "video_tools"), (Path(ffprobe), "video_tools")),
        dist_dir,
        arguments.work_dir.resolve(),
    )
    completed = subprocess.run(command, cwd=REPOSITORY_ROOT, check=False)
    if completed.returncode != 0:
        print(f"PyInstaller failed with exit code {completed.returncode}.", file=sys.stderr)
        return completed.returncode

    problems = build_app_verify_embedded_tools(
        build_app_embedded_tools_root(dist_dir, arguments.name), hashes
    )
    if problems:
        print("BUILD VERIFICATION FAILED", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    output_kind = {"darwin": "macos-app", "win32": "windows-folder"}.get(
        sys.platform, "linux-folder"
    )
    output_path = (
        dist_dir / f"{arguments.name}.app"
        if sys.platform == "darwin"
        else dist_dir / arguments.name
    )
    documents_dir = (
        output_path / "Contents" / "Resources" if output_kind == "macos-app" else output_path
    )
    try:
        build_app_omit_windows_store_system_dlls(
            output_path / "_internal", arguments.store_managed
        )
    except (BuildError, OSError) as error:
        print(f"Windows Store system DLL review failed: {error}", file=sys.stderr)
        return 1
    if arguments.store_managed:
        marker = build_app_embedded_tools_root(dist_dir, arguments.name).parent / STORE_MARKER
        marker.write_text("Store-managed distribution\n", encoding="utf-8")
    documents_dir.mkdir(parents=True, exist_ok=True)
    license_name = _copy_project_license(documents_dir)
    if arguments.ffmpeg_license is not None:
        provider_licence = Path(arguments.ffmpeg_license).expanduser()
        if provider_licence.is_file():
            shutil.copy2(provider_licence, documents_dir / "FFMPEG-LICENSE.txt")
        else:
            print(
                f"Warning: --ffmpeg-license {provider_licence} does not exist.",
                file=sys.stderr,
            )
    notices = build_app_notices(
        tools_report, "Store package" if arguments.store_managed else _build_app_provider(arguments.ffmpeg_bin, ffmpeg),
        arguments.ffmpeg_license
    )
    if runtime_notices is not None:
        build_app_stage_runtime_notices(documents_dir, runtime_notices)
        notices += f"Supplemental runtime notices: {RUNTIME_NOTICES_NAME}.\n"
    manifest = build_app_manifest(
        arguments.name,
        output_kind,
        output_path,
        tools_report,
        hashes,
        license_name,
        generated_utc,
    )
    if runtime_notices is not None:
        manifest["licenses"]["runtime_notices"] = RUNTIME_NOTICES_NAME
    manifest["runtime"] = runtime_report
    if arguments.store_managed:
        # Customer-facing metadata should not contain the builder's user name.
        manifest["build"].pop("python_executable", None)
        manifest["output"].pop("path", None)
        manifest["runtime"].pop("python_executable", None)
    manifest["distribution"] = "store" if arguments.store_managed else "standalone"
    # PyInstaller rewrites Mach-O load paths and signatures, so packaged hashes
    # differ legitimately from the inputs. Record both identities explicitly.
    manifest["input_hashes"] = hashes
    embedded_root = build_app_embedded_tools_root(dist_dir, arguments.name)
    suffix = ".exe" if sys.platform == "win32" else ""
    manifest["hashes"] = {name: build_app_sha256(embedded_root / f"{name}{suffix}") for name in ("ffmpeg", "ffprobe")}
    payload = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    (documents_dir / "BUILD-MANIFEST.json").write_text(payload, encoding="utf-8")
    (documents_dir / NOTICES_NAME).write_text(notices, encoding="utf-8")
    (output_path.parent / f"{output_path.name}.manifest.json").write_text(
        payload, encoding="utf-8"
    )

    if sys.platform == "darwin":
        try:
            # PyInstaller defaults to 0.0.0. Stamp the local bundle as well as
            # the later distribution copy so Finder shows the right version.
            info_path = output_path / "Contents" / "Info.plist"
            if info_path.is_file():
                info = plistlib.loads(info_path.read_bytes())
                info.update(CFBundleShortVersionString=APPLICATION_VERSION,
                            CFBundleVersion=APPLICATION_VERSION, LSMinimumSystemVersion="13.0")
                icon_path = REPOSITORY_ROOT / "packaging" / "macos" / "AppIcon.icns"
                if icon_path.is_file():
                    shutil.copy2(icon_path, documents_dir / "AppIcon.icns")
                    info["CFBundleIconFile"] = "AppIcon.icns"
                info_path.write_bytes(plistlib.dumps(info))
            if not arguments.store_managed:
                build_app_dialog_helper(output_path)
        except (BuildError, OSError, subprocess.SubprocessError) as error:
            print(f"Startup reporter build failed; refusing this build: {error}", file=sys.stderr)
            return 1
        signing = subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(output_path)], check=False
        )
        if signing.returncode != 0:
            print("Ad-hoc code signing failed; refusing this build.", file=sys.stderr)
            return 1

    print(f"Bundle: {output_path}")
    print(f"Manifest: {output_path.parent / (output_path.name + '.manifest.json')}")
    print("Now run the frozen self-test with a cleared PATH.")
    return 0


def _copy_project_license(documents_dir: Path) -> str | None:
    """Copy the optional project licence into the bundle without editing it."""

    licence = REPOSITORY_ROOT / "LICENSE.txt"
    if not licence.is_file():
        return None
    shutil.copy2(licence, documents_dir / licence.name)
    return licence.name


if __name__ == "__main__":
    raise SystemExit(build_app_main())
