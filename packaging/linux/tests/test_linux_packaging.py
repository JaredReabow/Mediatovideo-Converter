"""Host-independent checks for the Linux paid packaging helper."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

LINUX_PACKAGING_DIR = Path(__file__).resolve().parents[1]
REPOSITORY_ROOT = LINUX_PACKAGING_DIR.parents[1]


def load_helper():
    """Load build_linux_package.py without requiring it to be a package."""
    spec = importlib.util.spec_from_file_location(
        "build_linux_package", LINUX_PACKAGING_DIR / "build_linux_package.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


helper = load_helper()


def make_tool_folder(root: Path) -> Path:
    """Create an empty ffmpeg/ffprobe pair for path-only preflight checks."""
    folder = root / "ffmpeg-bin"
    folder.mkdir(parents=True)
    for name in ("ffmpeg", "ffprobe"):
        tool = folder / name
        tool.write_bytes(b"#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
    (root / "FFMPEG-LICENSE.txt").write_text("licence\n", encoding="utf-8")
    return folder


def make_bundle(root: Path, version: str = "0.4.3") -> Path:
    """Create the minimal onedir layout that the helper verifies."""
    bundle = root / helper.APPLICATION_NAME
    internal = bundle / "_internal"
    internal.mkdir(parents=True)
    executable = bundle / helper.APPLICATION_NAME
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    (internal / helper.STORE_MARKER).write_text("Store-managed distribution\n")
    manifest = {
        "application": {"name": helper.APPLICATION_NAME, "version": version},
        "tools": {
            "tools": {
                "ffmpeg": {
                    "version": "8.1.2",
                    "configuration": "--enable-gpl --enable-version3",
                },
                "ffprobe": {"version": "8.1.2", "configuration": "--enable-gpl"},
            }
        },
    }
    (bundle / "BUILD-MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    (bundle / "THIRD-PARTY-NOTICES.txt").write_text("notices\n", encoding="utf-8")
    return bundle


class DesktopAndMetainfoTests(unittest.TestCase):
    def test_desktop_entry_matches_installed_command(self) -> None:
        entry = helper.linux_package_desktop_entry()
        self.assertIn("Type=Application\n", entry)
        self.assertIn(f"Exec={helper.WRAPPER_NAME}\n", entry)
        self.assertIn(f"Icon={helper.APPLICATION_ID}\n", entry)
        self.assertIn("Categories=AudioVideo;Video;Utility;\n", entry)
        self.assertIn("Terminal=false\n", entry)

    def test_metainfo_parses_and_matches_release(self) -> None:
        document = helper.linux_package_metainfo(
            "0.4.3", "MIT", "2026-12-17"
        )
        root = ElementTree.fromstring(document)
        self.assertEqual(root.get("type"), "desktop-application")
        self.assertEqual(root.findtext("id"), helper.APPLICATION_ID)
        self.assertEqual(root.findtext("project_license"), "MIT")
        launchable = root.find("launchable")
        self.assertIsNotNone(launchable)
        self.assertEqual(launchable.get("type"), "desktop-id")
        self.assertEqual(launchable.text, f"{helper.APPLICATION_ID}.desktop")
        release = root.find("releases/release")
        self.assertIsNotNone(release)
        self.assertEqual(release.get("version"), "0.4.3")
        self.assertEqual(release.get("date"), "2026-12-17")

    def test_icon_is_valid_svg(self) -> None:
        icon = LINUX_PACKAGING_DIR / "assets" / f"{helper.APPLICATION_ID}.svg"
        root = ElementTree.parse(icon).getroot()
        self.assertTrue(root.tag.endswith("svg"))
        self.assertEqual(root.get("viewBox"), "0 0 512 512")


class InstallScriptTests(unittest.TestCase):
    def test_rendered_installer_has_no_placeholders_and_parses(self) -> None:
        rendered = helper.linux_package_install_script("0.4.3")
        self.assertNotIn("@APPLICATION_NAME@", rendered)
        self.assertNotIn("@APPLICATION_ID@", rendered)
        self.assertNotIn("@WRAPPER_NAME@", rendered)
        self.assertNotIn("@VERSION@", rendered)
        self.assertIn("PACKAGE_VERSION=\"0.4.3\"", rendered)
        with tempfile.TemporaryDirectory() as temporary:
            script = Path(temporary) / "install.sh"
            script.write_text(rendered, encoding="utf-8")
            result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)


class BuildCommandTests(unittest.TestCase):
    def test_command_always_builds_a_store_managed_bundle(self) -> None:
        command = helper.linux_package_build_command(
            "/usr/bin/python3",
            Path("/repo"),
            Path("/tools"),
            Path("/out"),
            Path("/work"),
            Path("/tools/LICENSE"),
        )
        text = " ".join(command)
        self.assertIn("--store-managed", command)
        self.assertIn("--ffmpeg-bin /tools", text)
        self.assertIn("--output-dir /out", text)
        self.assertIn("--ffmpeg-license /tools/LICENSE", text)
        self.assertNotIn("--allow-missing-ffmpeg-license", command)

    def test_archive_name_is_versioned_for_x64(self) -> None:
        self.assertEqual(
            helper.linux_package_archive_name("0.4.3"),
            "Mediatovideo-Converter-0.4.3-linux-x64.tar.gz",
        )


class PreflightTests(unittest.TestCase):
    def test_refuses_non_linux_host_and_missing_licence(self) -> None:
        problems = helper.linux_package_preflight(
            None,
            None,
            host_platform="darwin",
            machine="arm64",
            verify_tools=False,
        )
        text = " ".join(problems)
        self.assertIn("Linux x64", text)
        self.assertIn("--ffmpeg-bin", text)
        self.assertIn("--ffmpeg-license", text)

    def test_accepts_linux_x64_tool_pair(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = make_tool_folder(root)
            problems = helper.linux_package_preflight(
                folder,
                root / "FFMPEG-LICENSE.txt",
                host_platform="linux",
                machine="x86_64",
                verify_tools=False,
            )
        self.assertEqual(problems, [])

    def test_missing_tool_in_folder_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "bin"
            folder.mkdir()
            (folder / "ffmpeg").write_text("x", encoding="utf-8")
            licence = root / "LICENSE"
            licence.write_text("x", encoding="utf-8")
            problems = helper.linux_package_preflight(
                folder,
                licence,
                host_platform="linux",
                machine="x86_64",
                verify_tools=False,
            )
        self.assertTrue(any("missing a tool" in problem for problem in problems))


class BundleAndStageTests(unittest.TestCase):
    def test_verify_bundle_requires_the_store_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            bundle = make_bundle(Path(temporary))
            self.assertEqual(helper.linux_package_verify_bundle(bundle), [])
            (bundle / "_internal" / helper.STORE_MARKER).unlink()
            problems = helper.linux_package_verify_bundle(bundle)
        self.assertTrue(any("store-managed marker" in problem for problem in problems))

    def test_stage_produces_installable_layout_and_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = make_bundle(root)
            payload = root / "payload" / "Mediatovideo-Converter-0.4.3-linux-x64"
            paths = helper.linux_package_stage(payload, bundle, "0.4.3", "MIT")
            self.assertTrue((paths["bundle"] / "_internal" / helper.STORE_MARKER).is_file())
            self.assertTrue(paths["installer"].is_file())
            self.assertTrue(paths["installer"].stat().st_mode & 0o111)
            self.assertIn("Icon=" + helper.APPLICATION_ID, paths["desktop"].read_text())
            metainfo = ElementTree.parse(paths["metainfo"]).getroot()
            release = metainfo.find("releases/release")
            self.assertIsNotNone(release)
            self.assertEqual(release.get("version"), "0.4.3")
            notice = (payload / "NOTICE.txt").read_text(encoding="utf-8")
            self.assertIn("ffmpeg: 8.1.2", notice)
            buyer = (payload / "README.txt").read_text(encoding="utf-8")
            self.assertIn("install.sh", buyer)

            archive = root / helper.linux_package_archive_name("0.4.3")
            helper.linux_package_archive(payload, archive)
            with tarfile.open(archive) as opened:
                names = opened.getnames()
            self.assertIn("Mediatovideo-Converter-0.4.3-linux-x64/install.sh", names)
            self.assertIn(
                "Mediatovideo-Converter-0.4.3-linux-x64/Mediatovideo Converter/"
                + helper.APPLICATION_NAME,
                names,
            )
            digest = helper.linux_package_sha256(archive)
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), digest)


class SelfTestReportTests(unittest.TestCase):
    def test_report_outside_bundle_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            report = {
                "ok": True,
                "frozen": True,
                "path": "",
                "video": {"ffmpeg": "/usr/bin/ffmpeg", "ffprobe": "/usr/bin/ffprobe"},
            }
            problems = helper.linux_package_self_test_problems(report, Path(temporary))
        self.assertTrue(any("outside the bundle" in problem for problem in problems))

    def test_clean_report_inside_bundle_passes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            bundle = make_bundle(Path(temporary))
            tools = bundle / "_internal" / "video_tools"
            tools.mkdir()
            report = {
                "ok": True,
                "frozen": True,
                "path": "",
                "video": {
                    "ffmpeg": str(tools / "ffmpeg"),
                    "ffprobe": str(tools / "ffprobe"),
                },
            }
            self.assertEqual(helper.linux_package_self_test_problems(report, bundle), [])


class LibraryCheckTests(unittest.TestCase):
    def test_unresolved_library_is_reported(self) -> None:
        output = "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x1)\n\tlibfoo.so.1 => not found\n"
        problems = helper.linux_package_library_problems(
            Path("/bundle/Mediatovideo Converter"),
            runner=lambda command: (0, output),
            host_platform="linux",
        )
        self.assertEqual(len(problems), 1)
        self.assertIn("libfoo.so.1", problems[0])

    def test_static_binary_is_not_a_failure(self) -> None:
        problems = helper.linux_package_library_problems(
            Path("/bundle/Mediatovideo Converter"),
            runner=lambda command: (1, "\tnot a dynamic executable\n"),
            host_platform="linux",
        )
        self.assertEqual(problems, [])


class InstallerRunTests(unittest.TestCase):
    def test_installer_installs_and_uninstalls_a_staged_payload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = make_bundle(root)
            payload = root / "payload" / "Mediatovideo-Converter-0.4.3-linux-x64"
            helper.linux_package_stage(payload, bundle, "0.4.3", "MIT")

            prefix = root / "prefix"
            data_home = root / "data"
            environment = {
                "PREFIX": str(prefix),
                "XDG_DATA_HOME": str(data_home),
                "HOME": str(root),
            }
            installed = subprocess.run(
                ["bash", str(payload / "install.sh")],
                capture_output=True,
                text=True,
                env=environment,
            )
            self.assertEqual(installed.returncode, 0, installed.stderr)

            app_dir = prefix / "share" / "mediatovideo-converter"
            wrapper = prefix / "bin" / helper.WRAPPER_NAME
            desktop = data_home / "applications" / f"{helper.APPLICATION_ID}.desktop"
            self.assertTrue((app_dir / helper.APPLICATION_NAME).is_file())
            self.assertTrue((app_dir / ".packaged-by-mediatovideo-installer").is_file())
            self.assertTrue(wrapper.is_file())
            self.assertIn(f'exec "{app_dir}/{helper.APPLICATION_NAME}"', wrapper.read_text())
            self.assertIn(f'Exec="{app_dir}/{helper.APPLICATION_NAME}"', desktop.read_text())
            self.assertTrue(
                (data_home / f"metainfo/{helper.APPLICATION_ID}.metainfo.xml").is_file()
            )
            self.assertTrue(
                (data_home / f"icons/hicolor/scalable/apps/{helper.APPLICATION_ID}.svg").is_file()
            )

            removed = subprocess.run(
                ["bash", str(payload / "install.sh"), "--uninstall"],
                capture_output=True,
                text=True,
                env=environment,
            )
            self.assertEqual(removed.returncode, 0, removed.stderr)
            self.assertFalse(app_dir.exists())
            self.assertFalse(wrapper.exists())
            self.assertFalse(desktop.exists())


if __name__ == "__main__":
    unittest.main()
