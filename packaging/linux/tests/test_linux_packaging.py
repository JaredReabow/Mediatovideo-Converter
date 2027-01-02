"""Host-independent checks for the Linux paid packaging helper."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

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
            "ffmpeg": {
                "version": "8.1.2",
                "configuration": "configuration: --prefix=/home/builder/work/prefix "
                                 "--enable-gpl --extra-ldflags=-L/home/builder/work/lib",
            },
            "ffprobe": {"version": "8.1.2", "configuration": "--enable-gpl"},
        },
    }
    (bundle / "BUILD-MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    (bundle / "LICENSE.txt").write_text("Paid application licence\n", encoding="utf-8")
    (bundle / "THIRD-PARTY-NOTICES.txt").write_text(
        "--prefix=/home/builder/work/prefix --extra-cflags=-I/home/builder/work/deps/usr/include\n",
        encoding="utf-8",
    )
    return bundle


class DesktopAndMetainfoTests(unittest.TestCase):
    def test_desktop_entry_matches_installed_command(self) -> None:
        entry = helper.linux_package_desktop_entry()
        self.assertIn("Type=Application\n", entry)
        self.assertIn(f"Exec={helper.WRAPPER_NAME}\n", entry)
        self.assertIn(f"Icon={helper.APPLICATION_ID}\n", entry)
        self.assertIn("Categories=AudioVideo;Video;Audio;\n", entry)
        self.assertIn("Terminal=false\n", entry)

    def test_metainfo_parses_and_matches_release(self) -> None:
        document = helper.linux_package_metainfo(
            "0.4.3", helper.PROJECT_LICENSE, "2026-12-17"
        )
        root = ElementTree.fromstring(document)
        self.assertEqual(root.get("type"), "desktop-application")
        self.assertEqual(root.findtext("id"), helper.APPLICATION_ID)
        self.assertEqual(root.findtext("project_license"), "LicenseRef-Mediatovideo-Paid")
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

    def test_metainfo_escapes_text_and_attributes_without_injecting_markup(self) -> None:
        version = '0.5.0" test="yes'
        licence = "<test> & 'quoted'"
        date = '2026-12-30" extra="attribute'
        root = ElementTree.fromstring(helper.linux_package_metainfo(version, licence, date))
        self.assertEqual(root.findtext("project_license"), licence)
        self.assertEqual(root.find("releases/release").attrib, {
            "version": version, "date": date, "type": "stable",
        })
        self.assertIn("Trim and convert video and audio", root.findtext("summary"))
        self.assertIn("camera .media", "".join(root.find("description").itertext()))

    def test_rejects_shell_and_path_injection(self) -> None:
        for version in ('0.5.0"$(id)', "0.5.0/../other", "0.5.0\n", "$HOME"):
            with self.subTest(version=version), self.assertRaises(ValueError):
                helper.linux_package_install_script(version)
            with self.subTest(version=version), self.assertRaises(ValueError):
                helper.linux_package_archive_name(version)
        with self.assertRaises(ValueError):
            helper.linux_package_desktop_entry("program\nExec=other")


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
        self.assertNotIn("--runtime-notices", command)

    def test_command_forwards_selected_runtime_notice_as_one_argument(self) -> None:
        notice = Path("/notices/Linux runtime notice.txt")
        command = helper.linux_package_build_command(
            "/usr/bin/python3", Path("/repo"), Path("/tools"),
            Path("/out"), Path("/work"), Path("/tools/LICENSE"),
            runtime_notices=notice,
        )
        position = command.index("--runtime-notices")
        self.assertEqual(command[position + 1], str(notice))

    def test_archive_name_is_versioned_for_x64(self) -> None:
        self.assertEqual(
            helper.linux_package_archive_name("0.4.3"),
            "Mediatovideo-Converter-0.4.3-linux-x64.tar.gz",
        )


class PreflightTests(unittest.TestCase):
    def test_optional_runtime_notice_must_be_nonempty_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = make_tool_folder(root)
            notice = root / "runtime notice.txt"
            for data in (None, b"", b"  \n", b"\xff"):
                if data is not None:
                    notice.write_bytes(data)
                problems = helper.linux_package_preflight(
                    folder, root / "FFMPEG-LICENSE.txt", host_platform="linux",
                    machine="x86_64", verify_tools=False, runtime_notices=notice,
                )
                with self.subTest(data=data):
                    self.assertTrue(any("--runtime-notices" in item for item in problems))
            notice.write_text("A runtime notice\n", encoding="utf-8")
            self.assertEqual(helper.linux_package_preflight(
                folder, root / "FFMPEG-LICENSE.txt", host_platform="linux",
                machine="x86_64", verify_tools=False, runtime_notices=notice,
            ), [])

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
    def test_selected_runtime_notice_is_forwarded_and_archived(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = make_tool_folder(root)
            output = root / "dist"
            bundle = make_bundle(output, helper.APPLICATION_VERSION)
            notice = root / "Linux runtime notice.txt"
            content = "Linux runtime notice with accented text: é\n".encode("utf-8")
            notice.write_bytes(content)
            (bundle / helper.build_app_tool.RUNTIME_NOTICES_NAME).write_bytes(content)
            arguments = [
                "--ffmpeg-bin", str(tools), "--ffmpeg-license", str(root / "FFMPEG-LICENSE.txt"),
                "--runtime-notices", str(notice), "--output-dir", str(output),
                "--work-dir", str(root / "work"), "--project-license", helper.PROJECT_LICENSE,
            ]
            with mock.patch.object(helper, "linux_package_preflight", return_value=[]), \
                 mock.patch.object(helper, "linux_package_library_problems", return_value=[]), \
                 mock.patch.object(helper.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(helper.linux_package_main(arguments), 0)
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("--runtime-notices") + 1], str(notice.resolve()))
            archive = output / helper.linux_package_archive_name(helper.APPLICATION_VERSION)
            member = (f"Mediatovideo-Converter-{helper.APPLICATION_VERSION}-linux-x64/"
                      f"{helper.APPLICATION_NAME}/{helper.build_app_tool.RUNTIME_NOTICES_NAME}")
            with tarfile.open(archive) as opened:
                self.assertEqual(opened.extractfile(member).read(), content)

    def test_selected_runtime_notice_must_match_built_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = make_tool_folder(root)
            output = root / "dist"
            bundle = make_bundle(output, helper.APPLICATION_VERSION)
            notice = root / "notice.txt"
            notice.write_text("selected\n", encoding="utf-8")
            arguments = [
                "--ffmpeg-bin", str(tools), "--ffmpeg-license", str(root / "FFMPEG-LICENSE.txt"),
                "--runtime-notices", str(notice), "--output-dir", str(output),
                "--work-dir", str(root / "work"), "--project-license", helper.PROJECT_LICENSE,
            ]
            with mock.patch.object(helper, "linux_package_preflight", return_value=[]), \
                 mock.patch.object(helper.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                for contents in (None, b"other\n"):
                    if contents is not None:
                        (bundle / helper.build_app_tool.RUNTIME_NOTICES_NAME).write_bytes(contents)
                    with self.subTest(contents=contents):
                        self.assertEqual(helper.linux_package_main(arguments), 1)
                        self.assertFalse((output / helper.linux_package_archive_name(
                            helper.APPLICATION_VERSION)).exists())

    def test_mutated_or_symlinked_runtime_notice_is_rejected(self) -> None:
        for mode in ("source_mutated", "staged_symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                tools = make_tool_folder(root)
                output = root / "dist"
                bundle = make_bundle(output, helper.APPLICATION_VERSION)
                notice = root / "notice.txt"
                notice.write_text("original\n", encoding="utf-8")
                staged = bundle / helper.build_app_tool.RUNTIME_NOTICES_NAME

                def fake_build(*args, **kwargs):
                    if mode == "source_mutated":
                        notice.write_text("changed\n", encoding="utf-8")
                        staged.write_text("changed\n", encoding="utf-8")
                    else:
                        staged.symlink_to(notice)
                    return SimpleNamespace(returncode=0)

                arguments = [
                    "--ffmpeg-bin", str(tools),
                    "--ffmpeg-license", str(root / "FFMPEG-LICENSE.txt"),
                    "--runtime-notices", str(notice), "--output-dir", str(output),
                    "--work-dir", str(root / "work"),
                    "--project-license", helper.PROJECT_LICENSE,
                ]
                with mock.patch.object(helper, "linux_package_preflight", return_value=[]), \
                     mock.patch.object(helper.subprocess, "run", side_effect=fake_build):
                    self.assertEqual(helper.linux_package_main(arguments), 1)
                self.assertFalse((output / helper.linux_package_archive_name(
                    helper.APPLICATION_VERSION)).exists())

    def test_changed_staged_payload_notice_cannot_be_archived(self) -> None:
        original_stage = helper.linux_package_stage
        for mode in ("different", "missing", "symlink", "directory"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                tools = make_tool_folder(root)
                output = root / "dist"
                bundle = make_bundle(output, helper.APPLICATION_VERSION)
                notice = root / "notice.txt"
                notice.write_text("verified\n", encoding="utf-8")
                (bundle / helper.build_app_tool.RUNTIME_NOTICES_NAME).write_bytes(
                    notice.read_bytes()
                )

                def change_staged_payload(*args, **kwargs):
                    paths = original_stage(*args, **kwargs)
                    staged_notice = paths["bundle"] / helper.build_app_tool.RUNTIME_NOTICES_NAME
                    if mode == "different":
                        staged_notice.write_text("changed\n", encoding="utf-8")
                    else:
                        staged_notice.unlink()
                        if mode == "symlink":
                            staged_notice.symlink_to(notice)
                        elif mode == "directory":
                            staged_notice.mkdir()
                    return paths

                arguments = [
                    "--ffmpeg-bin", str(tools),
                    "--ffmpeg-license", str(root / "FFMPEG-LICENSE.txt"),
                    "--runtime-notices", str(notice), "--output-dir", str(output),
                    "--work-dir", str(root / "work"),
                    "--project-license", helper.PROJECT_LICENSE,
                ]
                with mock.patch.object(helper, "linux_package_preflight", return_value=[]), \
                     mock.patch.object(helper, "linux_package_library_problems", return_value=[]), \
                     mock.patch.object(helper, "linux_package_stage", side_effect=change_staged_payload), \
                     mock.patch.object(helper.subprocess, "run", return_value=SimpleNamespace(returncode=0)):
                    self.assertEqual(helper.linux_package_main(arguments), 1)
                self.assertFalse((output / helper.linux_package_archive_name(
                    helper.APPLICATION_VERSION)).exists())

    def test_paid_stage_requires_licence_and_fixed_application_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = make_bundle(root)
            paid = helper.PROJECT_LICENSE
            for licence, name in (("LicenseRef-Free", helper.APPLICATION_NAME), (paid, "../other")):
                with self.assertRaises(ValueError):
                    helper.linux_package_stage(root / "payload", bundle, "0.5.0", licence, name)
            (bundle / "LICENSE.txt").unlink()
            with self.assertRaises(ValueError):
                helper.linux_package_stage(root / "payload", bundle, "0.5.0", paid)
            self.assertFalse((root / "payload").exists())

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
            paths = helper.linux_package_stage(payload, bundle, "0.4.3", helper.PROJECT_LICENSE)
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
            self.assertIn("ffprobe: 8.1.2", notice)
            self.assertNotIn("configuration: configuration:", notice)
            for path in (payload / "NOTICE.txt", paths["bundle"] / "BUILD-MANIFEST.json",
                         paths["bundle"] / "THIRD-PARTY-NOTICES.txt"):
                contents = path.read_text(encoding="utf-8")
                self.assertNotIn("/home/builder", contents)
                self.assertIn("--prefix=$WORK/prefix", contents)
            buyer = (payload / "README.txt").read_text(encoding="utf-8")
            self.assertIn("install.sh", buyer)
            self.assertIn("personal and internal business use", buyer)
            self.assertIn("redistribute the application", buyer)
            self.assertIn("Third-party components retain", buyer)
            self.assertIn("trim", buyer)
            self.assertIn("video or audio", buyer)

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


@unittest.skipUnless(os.name == "posix", "The installer requires a POSIX file system.")
class InstallerSafetyTests(unittest.TestCase):
    """Exercise installation in an isolated home without changing a real desktop."""

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.payload = self.root / "payload"
        self.prefix = self.root / "prefix"
        self.app = self.prefix / "share/mediatovideo-converter"
        self.wrapper = self.prefix / "bin" / helper.WRAPPER_NAME
        self.data = self.root / "data"
        self.desktop = self.data / "applications" / f"{helper.APPLICATION_ID}.desktop"
        self.env = {"HOME": str(self.root), "PREFIX": str(self.prefix), "XDG_DATA_HOME": str(self.data)}
        helper.linux_package_stage(
            self.payload, make_bundle(self.root, "0.5.0"), "0.5.0", helper.PROJECT_LICENSE
        )

    def install(self, *args: str, success: bool = True) -> None:
        result = subprocess.run(
            ["bash", str(self.payload / "install.sh"), *args], cwd=self.root,
            capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr + result.stdout)

    def test_refuses_unmarked_or_incorrectly_marked_directory(self) -> None:
        self.app.mkdir(parents=True)
        saved = self.app / "save-this"
        saved.write_text("unrelated")
        for marker in (None, "something else"):
            if marker:
                (self.app / ".packaged-by-mediatovideo-installer").write_text(marker)
            self.install(success=False)
            self.install("--uninstall", success=False)
            self.assertEqual(saved.read_text(), "unrelated")

    def test_rejects_symlinks_and_unowned_launchers(self) -> None:
        self.wrapper.parent.mkdir(parents=True)
        other = self.root / "private"
        other.write_text("unchanged")
        self.wrapper.symlink_to(other)
        self.install(success=False)
        self.assertEqual(other.read_text(), "unchanged")
        self.wrapper.unlink()
        self.wrapper.write_text("another application")
        self.install(success=False)
        self.assertEqual(self.wrapper.read_text(), "another application")
        self.wrapper.unlink()
        self.app.parent.symlink_to(self.root)
        self.install(success=False)
        self.assertFalse(self.app.exists())

    def test_safe_reinstall_and_uninstall_preserve_modified_files(self) -> None:
        self.install()
        self.install()
        self.desktop.write_text("modified")
        self.install(success=False)
        self.install("--uninstall", success=False)
        self.assertTrue(self.app.is_dir())
        self.assertEqual(self.desktop.read_text(), "modified")

    def test_incomplete_package_preserves_existing_installation(self) -> None:
        self.install()
        (self.payload / helper.APPLICATION_NAME / helper.APPLICATION_NAME).unlink()
        self.install(success=False)
        self.assertTrue((self.app / helper.APPLICATION_NAME).exists())

    def test_literal_shell_characters_and_desktop_field_codes(self) -> None:
        prefix = self.root / 'space " \\ $HOME $(touch BAD) `touch BAD2` %f'
        self.install("--prefix", str(prefix))
        wrapper = prefix / "bin" / helper.WRAPPER_NAME
        subprocess.run([str(wrapper)], env=self.env, cwd=self.root, check=True)
        self.assertFalse((self.root / "BAD").exists())
        self.assertFalse((self.root / "BAD2").exists())
        self.assertIn("%%f", self.desktop.read_text())
        self.assertIn(r"\\$HOME", self.desktop.read_text())
        self.install("--prefix", str(prefix), "--uninstall")
        self.assertFalse(wrapper.exists())

    def test_staging_prefix_uses_final_launch_path_and_no_live_home(self) -> None:
        stage = self.root / "staging"
        self.env.pop("XDG_DATA_HOME")
        self.env["DESTDIR"] = str(stage)
        self.install("--prefix", "/usr")
        wrapper = stage / "usr/bin" / helper.WRAPPER_NAME
        desktop = stage / "usr/share/applications" / f"{helper.APPLICATION_ID}.desktop"
        for launcher in (wrapper, desktop):
            self.assertIn("/usr/share/mediatovideo-converter/", launcher.read_text())
            self.assertNotIn(str(stage), launcher.read_text())
        self.assertFalse((self.root / ".local").exists())

    def test_rejects_unsafe_paths_before_creating_any_files(self) -> None:
        for path in ("../other", "/usr/../other", "line\nbreak", ""):
            self.install("--prefix", path, success=False)
        self.assertFalse(self.wrapper.exists())


class InstallerRunTests(unittest.TestCase):
    def test_installer_installs_and_uninstalls_a_staged_payload(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle = make_bundle(root)
            payload = root / "payload" / "Mediatovideo-Converter-0.4.3-linux-x64"
            helper.linux_package_stage(payload, bundle, "0.4.3", helper.PROJECT_LICENSE)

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
