#!/usr/bin/env python3
"""Build a paid-distribution Linux x64 package for Mediatovideo Converter.

The helper owns the Linux packaging contract. It validates the Linux x64
build host, delegates the native bundle to ``scripts/build_app.py`` with
``--ffmpeg-bin``, ``--output-dir`` and ``--store-managed``, then wraps the
result in a user-installable payload with desktop integration files, licence
pointers and checksums for a paid download or storefront listing.

The bundle stays store-managed: the application does not repair itself and
does not fall back to video tools installed on the machine, so a broken
installation is fixed by reinstalling the purchased package.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Callable, Sequence
from xml.sax.saxutils import escape, quoteattr

PACKAGING_LINUX_DIR = Path(__file__).resolve().parent
REPOSITORY_ROOT = PACKAGING_LINUX_DIR.parents[1]
ASSETS_DIR = PACKAGING_LINUX_DIR / "assets"

if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

SCRIPTS_DIR = REPOSITORY_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from mediatovideo_converter import __version__ as APPLICATION_VERSION  # noqa: E402
from mediatovideo_converter.distribution import STORE_MARKER  # noqa: E402
import build_app as build_app_tool  # noqa: E402

APPLICATION_ID = "com.jaredreabow.mediatovideo-converter"
APPLICATION_NAME = "Mediatovideo Converter"
EXECUTABLE_NAME = APPLICATION_NAME
WRAPPER_NAME = "mediatovideo-converter"
METADATA_LICENSE = "CC0-1.0"
PROJECT_LICENSE = "LicenseRef-Mediatovideo-Paid"
SUMMARY = "Trim and convert video and audio files"
HOMEPAGE_URL = "https://github.com/JaredReabow/Mediatovideo-Converter"
SUPPORTED_MACHINES = {"x86_64", "amd64"}
ToolRunner = Callable[[Sequence[str]], tuple[int, str]]


def linux_package_application_id() -> str:
    """Return the reverse-DNS application identity used by every asset."""

    return APPLICATION_ID


def linux_package_executable_name() -> str:
    """Return the onedir executable name produced by ``build_app.py``."""

    return EXECUTABLE_NAME


def linux_package_application_version() -> str:
    """Return the application version owned by ``mediatovideo_converter``."""

    return APPLICATION_VERSION


def linux_package_archive_name(version: str) -> str:
    """Return the paid-download archive name for one application version."""

    linux_package_validate_version(version)
    return f"Mediatovideo-Converter-{version}-linux-x64.tar.gz"


def linux_package_validate_version(version: str) -> None:
    """Restrict the version used in file names and the shell installer."""

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+(?:[-+][A-Za-z0-9._-]+)?", version):
        raise ValueError("A numeric release version such as 0.5.0 is required.")


def linux_package_desktop_entry(executable_path: str = WRAPPER_NAME) -> str:
    """Return the freedesktop desktop entry for the installed application."""

    if not re.fullmatch(r"[A-Za-z0-9_./+-]+", executable_path):
        raise ValueError("Specify a single unquoted desktop command without arguments.")
    return "".join(
        [
            "[Desktop Entry]\n",
            "Type=Application\n",
            f"Name={APPLICATION_NAME}\n",
            f"Comment={SUMMARY}\n",
            f"Exec={executable_path}\n",
            f"Icon={APPLICATION_ID}\n",
            "Terminal=false\n",
            "Categories=AudioVideo;Video;Audio;\n",
            "Keywords=video;audio;trim;convert;camera;media;mkv;mp4;ffmpeg;\n",
            "StartupNotify=true\n",
        ]
    )


def linux_package_metainfo(
    version: str,
    project_license: str,
    release_date: str | None = None,
) -> str:
    """Return the AppStream metainfo document for one release."""

    released = release_date or time.strftime("%Y-%m-%d", time.gmtime())
    return "".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>\n',
            '<component type="desktop-application">\n',
            f"  <id>{APPLICATION_ID}</id>\n",
            f"  <name>{APPLICATION_NAME}</name>\n",
            f"  <summary>{SUMMARY}</summary>\n",
            f"  <metadata_license>{METADATA_LICENSE}</metadata_license>\n",
            f"  <project_license>{escape(project_license)}</project_license>\n",
            '  <developer id="com.jaredreabow">\n',
            "    <name>Jared Reabow</name>\n",
            "  </developer>\n",
            "  <description>\n",
            "    <p>Preview a video, choose where it starts and ends, and save a new file.\n",
            "    Convert video and audio, extract a soundtrack or save a single frame.</p>\n",
            "    <p>Combine camera .media clips by folder or convert MKV recordings to MP4.\n",
            "    Conversion runs locally with the included FFmpeg and FFprobe tools.</p>\n",
            "  </description>\n",
            f'  <launchable type="desktop-id">{APPLICATION_ID}.desktop</launchable>\n',
            "  <provides>\n",
            f"    <binary>{WRAPPER_NAME}</binary>\n",
            "  </provides>\n",
            f'  <url type="homepage">{HOMEPAGE_URL}</url>\n',
            "  <branding>\n",
            '    <color type="primary">#2f6df6</color>\n',
            "  </branding>\n",
            "  <categories>\n",
            "    <category>AudioVideo</category>\n",
            "    <category>Video</category>\n",
            "    <category>Audio</category>\n",
            "  </categories>\n",
            '  <content_rating type="oars-1.1"/>\n',
            "  <releases>\n",
            f'    <release version={quoteattr(version)} date={quoteattr(released)} type="stable"/>\n',
            "  </releases>\n",
            "</component>\n",
        ]
    )


def linux_package_install_script(version: str) -> str:
    """Render ``install.sh`` for one package version."""

    linux_package_validate_version(version)
    template = (PACKAGING_LINUX_DIR / "install.sh").read_text(encoding="utf-8")
    replacements = {
        "@APPLICATION_NAME@": APPLICATION_NAME,
        "@APPLICATION_ID@": APPLICATION_ID,
        "@WRAPPER_NAME@": WRAPPER_NAME,
        "@VERSION@": version,
    }
    for placeholder, value in replacements.items():
        template = template.replace(placeholder, value)
    return template


def linux_package_build_command(
    python: str,
    repository_root: Path,
    ffmpeg_bin: Path,
    output_dir: Path,
    work_dir: Path,
    ffmpeg_license: Path | None = None,
    application_name: str = APPLICATION_NAME,
    runtime_notices: Path | None = None,
) -> list[str]:
    """Return the exact ``build_app.py`` invocation for a store-managed bundle."""

    command = [
        python,
        str(repository_root / "scripts" / "build_app.py"),
        "--name",
        application_name,
        "--ffmpeg-bin",
        str(ffmpeg_bin),
        "--output-dir",
        str(output_dir),
        "--work-dir",
        str(work_dir),
        "--store-managed",
    ]
    if ffmpeg_license is not None:
        command.extend(["--ffmpeg-license", str(ffmpeg_license)])
    if runtime_notices is not None:
        command.extend(["--runtime-notices", str(runtime_notices)])
    return command


def linux_package_preflight(
    ffmpeg_bin: Path | None,
    ffmpeg_license: Path | None,
    host_platform: str | None = None,
    machine: str | None = None,
    verify_tools: bool = True,
    runner: ToolRunner | None = None,
    runtime_notices: Path | None = None,
) -> list[str]:
    """Return every problem that blocks a paid Linux x64 package."""

    problems: list[str] = []
    current_platform = host_platform or sys.platform
    current_machine = (machine or platform.machine()).lower()
    if current_platform != "linux":
        problems.append(
            f"this host is {current_platform!r}; build the Linux x64 package on Linux x64"
        )
    if current_machine not in SUPPORTED_MACHINES:
        problems.append(f"this host is {current_machine!r}; only Linux x64 is packaged")
    if ffmpeg_bin is None:
        problems.append("--ffmpeg-bin is required and must contain ffmpeg and ffprobe")
    elif not ffmpeg_bin.is_dir():
        problems.append(f"--ffmpeg-bin {ffmpeg_bin} is not a directory")
    if ffmpeg_license is None:
        problems.append(
            "--ffmpeg-license is required for paid distribution so the provider "
            "licence travels with the package"
        )
    elif not ffmpeg_license.is_file():
        problems.append(f"--ffmpeg-license {ffmpeg_license} does not exist")
    if runtime_notices is not None:
        try:
            build_app_tool.build_app_read_runtime_notices(runtime_notices)
        except build_app_tool.BuildError as error:
            problems.append(f"--runtime-notices: {error}")
    if problems:
        return problems

    try:
        from mediatovideo_converter.converter import (
            FFmpegCompatibilityError,
            FFmpegNotFoundError,
            converter_find_tools,
            converter_verify_tools,
        )
    except ModuleNotFoundError as error:
        return [f"the converter module is unavailable: {error}"]

    try:
        ffmpeg, ffprobe = converter_find_tools(ffmpeg_bin)
    except FFmpegNotFoundError as error:
        return [f"--ffmpeg-bin is missing a tool: {error}"]
    if not verify_tools:
        return problems
    try:
        converter_verify_tools(ffmpeg, ffprobe, runner=runner)
    except FFmpegCompatibilityError as error:
        problems.append(f"the packaged video tools are not usable: {error}")
    return problems


def linux_package_bundle_paths(
    output_dir: Path, application_name: str = APPLICATION_NAME
) -> tuple[Path, Path, Path]:
    """Return the bundle, its executable and the build's store-managed marker."""

    bundle = output_dir / application_name
    tools_root = build_app_tool.build_app_embedded_tools_root(
        output_dir, application_name, platform_name="linux"
    )
    return bundle, bundle / application_name, tools_root.parent / STORE_MARKER


def linux_package_verify_bundle(bundle: Path, application_name: str = APPLICATION_NAME) -> list[str]:
    """Return problems that make the built bundle unfit for packaging."""

    problems: list[str] = []
    if not bundle.is_dir():
        return [f"the native bundle is missing: {bundle}"]
    _bundle, executable, marker = linux_package_bundle_paths(bundle.parent, application_name)
    if not executable.is_file():
        problems.append(f"the bundle executable is missing: {executable}")
    if not marker.is_file():
        problems.append(
            f"the store-managed marker is missing: {marker} "
            "(the bundle would allow in-app repair)"
        )
    return problems


def linux_package_verify_runtime_notices(bundle: Path, expected: bytes) -> list[str]:
    """Check that the bundle carries the selected notices as a regular file."""

    staged_path = bundle / build_app_tool.RUNTIME_NOTICES_NAME
    try:
        if not stat.S_ISREG(staged_path.lstat().st_mode):
            return ["the bundled runtime notices must be a regular file"]
        if staged_path.read_bytes() != expected:
            return ["the bundled runtime notices differ from the selected file"]
    except OSError as error:
        return [f"the bundled runtime notices could not be verified: {error}"]
    return []


def linux_package_library_problems(
    executable: Path, runner: ToolRunner | None = None, host_platform: str | None = None
) -> list[str]:
    """Return unresolved shared libraries reported by ``ldd``, if available."""

    if (host_platform or sys.platform) != "linux":
        return []
    command = ["ldd", str(executable)]
    if runner is not None:
        status, output = runner(command)
    else:
        try:
            completed = subprocess.run(
                command, capture_output=True, text=True, check=False, timeout=120
            )
        except FileNotFoundError:
            print("warning: ldd is unavailable; skipping the shared-library check", file=sys.stderr)
            return []
        status, output = completed.returncode, completed.stdout + completed.stderr
    if status != 0:
        if "not a dynamic executable" in output:
            return []
        return [f"ldd failed for {executable}: {output.strip()[-800:]}"]
    missing = sorted({line.strip() for line in output.splitlines() if "not found" in line})
    return [f"unresolved shared library: {line}" for line in missing]


def linux_package_stage(
    payload_dir: Path,
    bundle: Path,
    version: str,
    project_license: str,
    application_name: str = APPLICATION_NAME,
    release_date: str | None = None,
) -> dict[str, Path]:
    """Lay out the installable payload and return its key paths."""

    linux_package_validate_version(version)
    if application_name != APPLICATION_NAME or project_license != PROJECT_LICENSE:
        raise ValueError("The name and licence must match the paid Linux application.")
    if not (bundle / "LICENSE.txt").is_file():
        raise ValueError("The paid application licence is missing from the bundle.")
    payload_dir.mkdir(parents=True, exist_ok=True)
    target = payload_dir / application_name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(bundle, target, symlinks=True)

    # The Linux FFmpeg recipe embeds its absolute --prefix, include and library
    # paths in the reported configuration. Use the source kit's WORK variable
    # in buyer documents while preserving the full build flags and tool hashes.
    for document in ("BUILD-MANIFEST.json", "THIRD-PARTY-NOTICES.txt"):
        path = target / document
        contents = path.read_text(encoding="utf-8")
        work = re.search(r'--prefix=(/[^\s"]+)/prefix(?:\s|"|$)', contents)
        if work:
            path.write_text(contents.replace(work[1] + "/", "$WORK/"), encoding="utf-8")

    desktop = payload_dir / f"{APPLICATION_ID}.desktop"
    desktop.write_text(linux_package_desktop_entry(), encoding="utf-8")
    installer = payload_dir / "install.sh"
    installer.write_text(linux_package_install_script(version), encoding="utf-8")
    installer.chmod(0o755)

    share = payload_dir / "share"
    icon_target = share / "icons" / "hicolor" / "scalable" / "apps" / f"{APPLICATION_ID}.svg"
    icon_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ASSETS_DIR / f"{APPLICATION_ID}.svg", icon_target)
    desktop_target = share / "applications" / f"{APPLICATION_ID}.desktop"
    desktop_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(desktop, desktop_target)
    metainfo_target = share / "metainfo" / f"{APPLICATION_ID}.metainfo.xml"
    metainfo_target.parent.mkdir(parents=True, exist_ok=True)
    metainfo_target.write_text(
        linux_package_metainfo(version, project_license, release_date), encoding="utf-8"
    )

    (payload_dir / "README.txt").write_text(
        linux_package_buyer_readme(version, project_license, application_name),
        encoding="utf-8",
    )
    (payload_dir / "NOTICE.txt").write_text(
        linux_package_notice(payload_dir, application_name), encoding="utf-8"
    )
    return {
        "payload": payload_dir,
        "bundle": target,
        "installer": installer,
        "desktop": desktop,
        "metainfo": metainfo_target,
        "icon": icon_target,
    }


def linux_package_buyer_readme(
    version: str, project_license: str, application_name: str = APPLICATION_NAME
) -> str:
    """Return the short instructions shipped to a paying customer."""

    return "".join(
        [
            f"{application_name} {version} for Linux x64\n",
            "===========================================\n",
            "\n",
            "Preview a file, trim a clip, convert video or audio, or save a single\n",
            "frame. You can also combine camera .media clips or convert MKV to MP4.\n",
            "\n",
            "Verify the download with its .sha256 file before extracting. From the\n",
            "extracted folder, install for your account without administrator rights.\n",
            "\n",
            "  ./install.sh\n",
            "\n",
            "To remove the application, run this from the same extracted folder.\n",
            "\n",
            "  ./install.sh --uninstall\n",
            "\n",
            "The installer places the self-contained application in\n",
            "~/.local/share/mediatovideo-converter, adds a command named\n",
            "mediatovideo-converter and registers the desktop entry and icon.\n",
            "\n",
            "The package carries its own Python, Tk, FFmpeg and FFprobe. It does not\n",
            "use video tools installed on the machine and it does not repair itself.\n",
            "If files are damaged, install the latest purchased package again over\n",
            "the old copy.\n",
            "\n",
            f"Application licence  {project_license}\n",
            "Your purchase covers personal and internal business use. You may not\n",
            "redistribute the application. Third-party components retain their own\n",
            f"licences and rights. See {application_name}/LICENSE.txt and\n",
            f"{application_name}/THIRD-PARTY-NOTICES.txt for details.\n",
            f"Build provenance and hashes are in {application_name}/BUILD-MANIFEST.json.\n",
            "\n",
            "Home page: " + HOMEPAGE_URL + "\n",
        ]
    )


def linux_package_notice(payload_dir: Path, application_name: str = APPLICATION_NAME) -> str:
    """Return the paid-distribution notice, reusing the bundle's own manifest."""

    manifest_path = payload_dir / application_name / "BUILD-MANIFEST.json"
    lines = [
        "PAID DISTRIBUTION NOTICE",
        "=========================",
        "",
        f"{application_name} is distributed as a store-managed package. The bundled",
        "application does not modify itself or download repair components.",
        "",
    ]
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except ValueError:
            manifest = {}
        application = manifest.get("application") or {}
        tools = manifest.get("tools") or {}
        lines.append(f"Application version: {application.get('version', 'unknown')}")
        for name in ("ffmpeg", "ffprobe"):
            entry = tools.get(name) or {}
            lines.append(f"{name}: {entry.get('version', 'unknown')}")
            configuration = entry.get("configuration") or ""
            if configuration:
                lines.append(f"  configuration: {configuration.removeprefix('configuration: ')}")
        lines.append("")
        lines.append(
            "The paid application terms leave your third-party rights intact. "
            "See FFMPEG-LICENSE.txt in the application directory for the terms, "
            "source archive name and build instructions for the separate tools."
        )
    else:
        lines.append("The bundle manifest was not found; do not redistribute this copy.")
    lines.append("")
    return "\n".join(lines) + "\n"


def linux_package_archive(payload_dir: Path, archive_path: Path) -> None:
    """Write a gzip tar archive with the payload folder as its root."""

    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive_path, "w:gz") as archive:
        archive.add(payload_dir, arcname=payload_dir.name)


def linux_package_sha256(path: Path) -> str:
    """Return the SHA-256 digest for one file."""

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def linux_package_self_test_problems(
    report: dict[str, object], bundle_root: Path
) -> list[str]:
    """Return problems from the frozen self-test report of a built package."""

    problems: list[str] = []
    if report.get("ok") is not True:
        problems.append(f"the frozen self-test did not pass: {report.get('error') or report}")
    if report.get("frozen") is not True:
        problems.append("the self-test did not run in the frozen application")
    if report.get("path"):
        problems.append(f"the self-test saw an inherited PATH entry: {report.get('path')!r}")
    video = report.get("video") or {}
    paths: list[str] = []
    if isinstance(video, dict):
        paths = [video.get("ffmpeg"), video.get("ffprobe")]
        if not any(paths):
            paths = [value for value in video.values() if isinstance(value, str)]
    root = bundle_root.resolve()
    found = [Path(path).resolve() for path in paths if path]
    if len(found) != 2:
        problems.append(f"the self-test did not list both video tools: {report}")
    for resolved in found:
        if not resolved.is_relative_to(root):
            problems.append(f"a video tool ran outside the bundle: {resolved}")
    return problems


def linux_package_run_self_test(
    executable: Path,
    bundle_root: Path,
    timeout: int = 300,
    environment: dict[str, str] | None = None,
) -> list[str]:
    """Run ``--self-test`` with a cleared PATH and verify its report."""

    child_environment = {"PATH": "", "HOME": os.environ.get("HOME", str(Path.home()))}
    for name in (
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "XDG_RUNTIME_DIR",
        "LANG",
        "TMPDIR",
    ):
        if os.environ.get(name):
            child_environment[name] = os.environ[name]
    if environment:
        child_environment.update(environment)
    with tempfile.TemporaryDirectory(prefix="mediatovideo-selftest-") as temporary:
        report_path = Path(temporary) / "self-test.json"
        try:
            completed = subprocess.run(
                [str(executable), "--self-test", "--self-test-report", str(report_path)],
                capture_output=True,
                text=True,
                env=child_environment,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return [f"the frozen self-test did not finish within {timeout} seconds"]
        if not report_path.is_file():
            return [
                "the frozen self-test wrote no report; run it with a display or "
                f"xvfb-run. Exit {completed.returncode}: {completed.stderr[-800:]}"
            ]
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except ValueError as error:
            return [f"the self-test report is not valid JSON: {error}"]
    problems = linux_package_self_test_problems(report, bundle_root)
    if completed.returncode != 0:
        problems.insert(0, f"the frozen self-test exited {completed.returncode}")
    return problems


def linux_package_parser() -> argparse.ArgumentParser:
    """Return the command-line parser for the Linux packaging helper."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg-bin", type=Path, required=True,
                        help="folder containing both ffmpeg and ffprobe")
    parser.add_argument("--ffmpeg-license", type=Path, required=True,
                        help="provider licence file shipped with the paid package")
    parser.add_argument("--runtime-notices", type=Path, default=None,
                        help="optional runtime notice file matched to the packaged components")
    parser.add_argument("--output-dir", type=Path, default=REPOSITORY_ROOT / "dist",
                        help="directory that receives the bundle and the paid archive")
    parser.add_argument("--work-dir", type=Path, default=REPOSITORY_ROOT / "build" / "linux-package",
                        help="PyInstaller work directory")
    parser.add_argument("--version", default=APPLICATION_VERSION, choices=[APPLICATION_VERSION],
                        help="must match the release embedded in the application")
    parser.add_argument("--project-license", required=True, choices=[PROJECT_LICENSE],
                        help="AppStream identifier for the paid application licence")
    parser.add_argument("--name", default=APPLICATION_NAME, choices=[APPLICATION_NAME],
                        help="application name used by the native build")
    parser.add_argument("--check-only", action="store_true",
                        help="validate the host and tools, print the plan, then stop")
    parser.add_argument("--self-test", action="store_true",
                        help="run the frozen self-test with a cleared PATH after packaging")
    parser.add_argument("--self-test-timeout", type=int, default=300,
                        help="seconds allowed for the frozen self-test")
    parser.add_argument("--skip-assembly", action="store_true",
                        help="run the native build and verification without staging the archive")
    return parser


def linux_package_main(argv: Sequence[str] | None = None) -> int:
    """Validate, build, assemble and (optionally) smoke-test the paid package."""

    arguments = linux_package_parser().parse_args(argv)
    version = arguments.version or linux_package_application_version()
    problems = linux_package_preflight(
        arguments.ffmpeg_bin, arguments.ffmpeg_license,
        runtime_notices=arguments.runtime_notices,
    )
    if not (REPOSITORY_ROOT / "LICENSE.txt").is_file():
        problems.append("LICENSE.txt is required for the paid application")
    if problems:
        print("PACKAGE REFUSED", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 2

    expected_runtime_notices = None
    if arguments.runtime_notices is not None:
        try:
            expected_runtime_notices = build_app_tool.build_app_read_runtime_notices(
                arguments.runtime_notices
            )
        except build_app_tool.BuildError as error:
            print(f"PACKAGE REFUSED\n  - --runtime-notices: {error}", file=sys.stderr)
            return 2

    output_dir = arguments.output_dir.resolve()
    command = linux_package_build_command(
        sys.executable,
        REPOSITORY_ROOT,
        arguments.ffmpeg_bin.resolve(),
        output_dir,
        arguments.work_dir.resolve(),
        arguments.ffmpeg_license.resolve(),
        arguments.name,
        runtime_notices=arguments.runtime_notices.resolve() if arguments.runtime_notices else None,
    )
    if arguments.check_only:
        print("Linux x64 paid package preflight passed.")
        print("Build command: " + shlex.join(command))
        print("Archive: " + str(output_dir / linux_package_archive_name(version)))
        return 0

    print("Building the store-managed native bundle...", flush=True)
    completed = subprocess.run(command, cwd=REPOSITORY_ROOT, check=False)
    if completed.returncode != 0:
        print(f"build_app.py failed with exit code {completed.returncode}.", file=sys.stderr)
        return completed.returncode

    bundle, executable, _marker = linux_package_bundle_paths(output_dir, arguments.name)
    problems = linux_package_verify_bundle(bundle, arguments.name)
    if not problems and expected_runtime_notices is not None:
        problems = linux_package_verify_runtime_notices(bundle, expected_runtime_notices)
    if not problems:
        problems = linux_package_library_problems(executable)
    if problems:
        print("PACKAGE VERIFICATION FAILED", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    if arguments.self_test:
        print("Running the frozen self-test with a cleared PATH...", flush=True)
        problems = linux_package_run_self_test(
            executable, bundle, arguments.self_test_timeout
        )
        if problems:
            print("FROZEN SELF-TEST FAILED", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1

    if arguments.skip_assembly:
        print(f"Bundle: {bundle}")
        return 0

    payload_root = output_dir / "linux-payload"
    payload_dir = payload_root / f"Mediatovideo-Converter-{version}-linux-x64"
    if payload_dir.exists():
        shutil.rmtree(payload_dir)
    staged = linux_package_stage(
        payload_dir,
        bundle,
        version,
        arguments.project_license,
        arguments.name,
    )
    if expected_runtime_notices is not None:
        problems = linux_package_verify_runtime_notices(staged["bundle"], expected_runtime_notices)
        if problems:
            print("PACKAGE VERIFICATION FAILED", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 1
    archive_path = output_dir / linux_package_archive_name(version)
    linux_package_archive(payload_dir, archive_path)
    checksum = linux_package_sha256(archive_path)
    checksum_path = archive_path.with_name(archive_path.name + ".sha256")
    checksum_path.write_text(f"{checksum}  {archive_path.name}\n", encoding="utf-8")

    print(f"Archive: {archive_path}")
    print(f"SHA-256: {checksum}")
    print(f"Checksum file: {checksum_path}")
    print(f"Payload: {payload_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(linux_package_main())
