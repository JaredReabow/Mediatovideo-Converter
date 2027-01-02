"""Tests for bundled video-tool resolution, validation, and packaging."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from mediatovideo_converter import converter as converter_module
from mediatovideo_converter.converter import (
    FFmpegCompatibilityError,
    FFmpegNotFoundError,
    converter_find_tools,
    converter_minimum_versions,
    converter_verify_tools,
)
from mediatovideo_converter.models import (
    ConversionOptions,
    MediaGroup,
    NamingMode,
    OutputLayout,
    VideoFormat,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_app  # noqa: E402 - script import after sys.path adjustment


_TOOL_SUFFIX = ".exe" if os.name == "nt" else ""

def fake_tool_runner(
    version: str = "8.1.2",
    encoders: str = " V....D libx264  H.264 / AVC\n A....D aac     AAC\n",
    demuxers: str = " D  concat      Concatenated media files\n",
    configuration: str = "--enable-gpl --enable-version3",
):
    """Return a runner that answers like a supported FFmpeg build."""

    def run(command):
        if command[-1] == "-version":
            name = Path(command[0]).stem
            return 0, (
                f"{name} version {version} Copyright (c) 2000-2026\n"
                f"configuration: {configuration}\n"
            )
        if command[-1] == "-encoders":
            return 0, encoders
        if command[-1] == "-demuxers":
            return 0, demuxers
        return 1, ""

    return run


class ToolResolutionTests(unittest.TestCase):
    """Verify the resolution order owned by the converter module."""

    def setUp(self) -> None:
        converter_module._CONVERTER_TOOL_REPORT_CACHE.clear()

    def test_frozen_bundle_prefers_packaged_tools_over_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle_tools = root / "bundle" / "video_tools"
            bundle_tools.mkdir(parents=True)
            for name in ("ffmpeg", "ffprobe"):
                (bundle_tools / f"{name}{_TOOL_SUFFIX}").write_bytes(b"binary")
            path_dir = root / "path"
            path_dir.mkdir()
            for name in ("ffmpeg", "ffprobe"):
                (path_dir / f"{name}{_TOOL_SUFFIX}").write_bytes(b"other")

            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
                sys, "_MEIPASS", str(root / "bundle"), create=True
            ), mock.patch.dict(os.environ, {"PATH": str(path_dir)}):
                ffmpeg, ffprobe = converter_find_tools()

            self.assertEqual(ffmpeg, str(bundle_tools / f"ffmpeg{_TOOL_SUFFIX}"))
            self.assertEqual(ffprobe, str(bundle_tools / f"ffprobe{_TOOL_SUFFIX}"))

    def test_frozen_missing_pair_never_falls_back_to_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "bundle").mkdir()
            path_dir = root / "path"
            path_dir.mkdir()
            for name in ("ffmpeg", "ffprobe"):
                (path_dir / f"{name}{_TOOL_SUFFIX}").write_bytes(b"other")

            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
                sys, "_MEIPASS", str(root / "bundle"), create=True
            ), mock.patch.dict(os.environ, {"PATH": str(path_dir)}):
                with self.assertRaises(FFmpegNotFoundError):
                    converter_find_tools()

    def test_frozen_without_bundle_root_never_uses_path(self) -> None:
        with mock.patch.object(sys, 'frozen', True, create=True), mock.patch.object(sys, '_MEIPASS', None, create=True), mock.patch('shutil.which') as which:
            with self.assertRaises(FFmpegNotFoundError):
                converter_find_tools()
            which.assert_not_called()

    def test_frozen_empty_pair_is_reported_as_damaged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bundle_tools = root / "bundle" / "video_tools"
            bundle_tools.mkdir(parents=True)
            for name in ("ffmpeg", "ffprobe"):
                (bundle_tools / f"{name}{_TOOL_SUFFIX}").touch()

            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
                sys, "_MEIPASS", str(root / "bundle"), create=True
            ):
                with self.assertRaises(FFmpegNotFoundError):
                    converter_find_tools()

    def test_explicit_override_wins_over_frozen_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            override = root / "override"
            override.mkdir()
            bundle_tools = root / "bundle" / "video_tools"
            bundle_tools.mkdir(parents=True)
            for directory in (override, bundle_tools):
                for name in ("ffmpeg", "ffprobe"):
                    (directory / f"{name}{_TOOL_SUFFIX}").write_bytes(b"binary")

            with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
                sys, "_MEIPASS", str(root / "bundle"), create=True
            ):
                ffmpeg, _ffprobe = converter_find_tools(override)

            self.assertEqual(ffmpeg, str((override / f"ffmpeg{_TOOL_SUFFIX}").resolve()))

    def test_source_checkout_uses_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path_dir = Path(temporary)
            for name in ("ffmpeg", "ffprobe"):
                tool = path_dir / f"{name}{_TOOL_SUFFIX}"
                tool.write_bytes(b"binary")
                tool.chmod(tool.stat().st_mode | stat.S_IXUSR)

            with mock.patch.dict(os.environ, {"PATH": str(path_dir)}):
                ffmpeg, ffprobe = converter_find_tools()

            self.assertEqual(Path(ffmpeg).name.casefold(), f"ffmpeg{_TOOL_SUFFIX}")
            self.assertEqual(Path(ffprobe).name.casefold(), f"ffprobe{_TOOL_SUFFIX}")
            self.assertEqual(Path(ffmpeg).parent, Path(ffprobe).parent)


class ToolValidationTests(unittest.TestCase):
    """Verify the minimum version and capability policy."""

    def test_supported_pair_passes_and_reports_versions(self) -> None:
        report = converter_verify_tools("ffmpeg", "ffprobe", runner=fake_tool_runner())

        self.assertEqual(report["tools"]["ffmpeg"]["version"], "8.1.2")  # type: ignore[index]
        self.assertEqual(report["minimum_version"], converter_minimum_versions()["ffmpeg"])
        self.assertTrue(report["features"]["libx264"])  # type: ignore[index]
        self.assertTrue(report["features"]["concat"])  # type: ignore[index]

    def test_mac_store_requires_videotoolbox_and_rejects_gpl_tools(self) -> None:
        with self.assertRaisesRegex(FFmpegCompatibilityError, "GPL"):
            converter_verify_tools("ffmpeg", "ffprobe", fake_tool_runner(), macos_store=True)
        with self.assertRaisesRegex(FFmpegCompatibilityError, "h264_videotoolbox"):
            converter_verify_tools(
                "ffmpeg", "ffprobe", fake_tool_runner(configuration="--enable-videotoolbox"),
                macos_store=True,
            )
        runner = fake_tool_runner(
            encoders=" V..... h264_videotoolbox  H.264\n A..... aac  AAC\n",
            configuration="--enable-videotoolbox",
        )
        report = converter_verify_tools("ffmpeg", "ffprobe", runner, macos_store=True)
        self.assertTrue(report["features"]["h264_videotoolbox"])

    def test_newer_major_version_is_accepted(self) -> None:
        report = converter_verify_tools(
            "ffmpeg", "ffprobe", runner=fake_tool_runner(version="9.0.0")
        )

        self.assertEqual(report["tools"]["ffprobe"]["version"], "9.0.0")  # type: ignore[index]

    def test_old_version_is_rejected_with_the_minimum(self) -> None:
        with self.assertRaisesRegex(FFmpegCompatibilityError, "8.1.2"):
            converter_verify_tools(
                "ffmpeg", "ffprobe", runner=fake_tool_runner(version="7.1.0")
            )

    def test_missing_encoder_is_rejected(self) -> None:
        with self.assertRaisesRegex(FFmpegCompatibilityError, "libx264"):
            converter_verify_tools(
                "ffmpeg",
                "ffprobe",
                runner=fake_tool_runner(encoders=" A....D aac  AAC\n"),
            )

    def test_missing_concat_demuxer_is_rejected(self) -> None:
        with self.assertRaisesRegex(FFmpegCompatibilityError, "concat"):
            converter_verify_tools(
                "ffmpeg", "ffprobe", runner=fake_tool_runner(demuxers=" D  matroska\n")
            )

    def test_unparseable_version_is_rejected(self) -> None:
        with self.assertRaises(FFmpegCompatibilityError):
            converter_verify_tools(
                "ffmpeg", "ffprobe", runner=fake_tool_runner(version="N-113000-gabc")
            )


class ConversionGateTests(unittest.TestCase):
    """Verify a hand-picked folder cannot bypass the minimum versions."""

    def setUp(self) -> None:
        converter_module._CONVERTER_TOOL_REPORT_CACHE.clear()

    @unittest.skipIf(os.name == "nt", "POSIX fake tool script")
    def test_selected_old_override_is_rejected_at_conversion(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            for name in ("ffmpeg", "ffprobe"):
                script = tools / name
                script.write_text(
                    f"#!/bin/sh\necho '{name} version 8.0.0'\n", encoding="utf-8"
                )
                script.chmod(script.stat().st_mode | stat.S_IXUSR)
            clip = root / "2026" / "07" / "17" / "front" / "001.media"
            clip.parent.mkdir(parents=True)
            clip.write_bytes(b"clip")
            group = MediaGroup(
                day_root=root / "2026" / "07" / "17",
                year="2026",
                month="07",
                day="17",
                category="front",
                files=(clip,),
            )
            options = ConversionOptions(
                output_root=root / "output",
                output_layout=OutputLayout.FLAT,
                video_format=VideoFormat.MP4_H264,
                naming_mode=NamingMode.MONTH_DAY,
                ffmpeg_directory=tools,
            )

            with self.assertRaises(FFmpegCompatibilityError):
                converter_module.converter_convert((group,), options)


class BuilderTests(unittest.TestCase):
    """Verify the packaging command, guard rails, manifest, and notices."""

    def test_windows_store_omits_recorded_system_dlls_and_retains_vc_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(len(build_app.WINDOWS_STORE_SYSTEM_DLLS), 44)
            for name in build_app.WINDOWS_STORE_SYSTEM_DLLS:
                (root / name).write_bytes(b"system runtime")
            for name in ("VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "libffi-8.dll"):
                (root / name).write_bytes(b"retained runtime")
            removed = build_app.build_app_omit_windows_store_system_dlls(root, True, "win32")
            self.assertEqual(set(removed), build_app.WINDOWS_STORE_SYSTEM_DLLS)
            self.assertEqual({p.name for p in root.iterdir()},
                             {"VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "libffi-8.dll"})

    def test_unexpected_system_dlls_refuse_before_removing_anything(self) -> None:
        for unexpected in ("api-ms-win-core-unreviewed-l1-1-0.dll",
                           "ext-ms-win-unreviewed-l1-1-0.dll", "ucrtbased.dll"):
            with self.subTest(unexpected=unexpected), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                known = root / "ucrtbase.dll"
                known.write_bytes(b"known")
                (root / unexpected).write_bytes(b"unexpected")
                with self.assertRaisesRegex(build_app.BuildError, "review required"):
                    build_app.build_app_omit_windows_store_system_dlls(root, True, "win32")
                self.assertTrue(known.is_file())

    def test_system_dll_omission_preserves_other_build_modes(self) -> None:
        for platform_name, store in (("win32", False), ("linux", True), ("darwin", True)):
            with self.subTest(platform=platform_name, store=store), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                system_dll = root / "ucrtbase.dll"
                system_dll.write_bytes(b"untouched")
                self.assertEqual(build_app.build_app_omit_windows_store_system_dlls(root, store, platform_name), [])
                self.assertEqual(system_dll.read_bytes(), b"untouched")

    def test_nested_system_dll_is_refused_without_removing_root_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            known = root / "ucrtbase.dll"
            known.write_bytes(b"known")
            (root / "nested").mkdir()
            (root / "nested" / "ucrtbase.dll").write_bytes(b"nested")
            with self.assertRaisesRegex(build_app.BuildError, "review required"):
                build_app.build_app_omit_windows_store_system_dlls(root, True, "win32")
            self.assertTrue(known.is_file())

    def test_windows_store_rejects_internal_directory_junction(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            known = root / "ucrtbase.dll"
            known.write_bytes(b"preserve")
            with mock.patch.object(Path, "is_junction", return_value=True), self.assertRaisesRegex(
                build_app.BuildError, "unsafe Windows bundle"
            ):
                build_app.build_app_omit_windows_store_system_dlls(root, True, "win32")
            self.assertEqual(known.read_bytes(), b"preserve")

    def test_builder_applies_omission_to_windows_store_bundle(self) -> None:
        """Exercise the real builder path while simulating the Windows platform."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            internal = root / "dist" / "Fixture" / "_internal"
            embedded = internal / "video_tools"
            embedded.mkdir(parents=True)
            for name in ("ffmpeg.exe", "ffprobe.exe"):
                (tools / name).write_bytes(b"input")
                (embedded / name).write_bytes(b"bundled")
            (internal / "ucrtbase.dll").write_bytes(b"system")
            (internal / "VCRUNTIME140.dll").write_bytes(b"retained")
            notice = root / "ffmpeg-licence.txt"
            notice.write_text("provider", encoding="utf-8")
            with mock.patch.object(sys, "platform", "win32"), mock.patch.object(
                build_app, "converter_find_tools",
                return_value=(str(tools / "ffmpeg.exe"), str(tools / "ffprobe.exe")),
            ), mock.patch.object(build_app.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)):
                code = build_app.build_app_main(
                    ["--name", "Fixture", "--store-managed", "--ffmpeg-bin", str(tools),
                     "--ffmpeg-license", str(notice), "--output-dir", str(root / "dist"),
                     "--work-dir", str(root / "work")],
                    preflight=lambda: {"ok": True}, runner=fake_tool_runner(),
                )
            self.assertEqual(code, 0)
            self.assertFalse((internal / "ucrtbase.dll").exists())
            self.assertTrue((internal / "VCRUNTIME140.dll").is_file())

    @unittest.skipUnless(sys.platform == "darwin", "native macOS reporter compiler")
    def test_startup_reporter_compiles_as_signed_foreground_app(self) -> None:
        """A real applet retains an independent identity when Tk is broken."""
        import plistlib
        import subprocess

        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary) / "Fixture.app"
            (app / "Contents" / "Frameworks").mkdir(parents=True)
            helper = build_app.build_app_dialog_helper(app)
            with (helper / "Contents" / "Info.plist").open("rb") as stream:
                info = plistlib.load(stream)
            self.assertEqual(info["CFBundleIdentifier"],
                             build_app.MACOS_BUNDLE_IDENTIFIER + ".startup-reporter")
            self.assertNotIn("LSUIElement", info)
            self.assertTrue((helper / "Contents" / "Resources" / "Scripts" / "main.scpt").is_file())
            checked = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(helper)],
                                     capture_output=True, timeout=60)
            self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_pyinstaller_command_is_onedir_windowed_with_bundled_tools(self) -> None:
        command = build_app.build_app_pyinstaller_command(
            "App",
            Path("/repo/run_app.py"),
            ((Path("/tools/ffmpeg"), "video_tools"), (Path("/tools/ffprobe"), "video_tools")),
            Path("/out/dist"),
            Path("/out/build"),
            platform_name="darwin",
        )

        self.assertNotIn("--onefile", command)
        self.assertIn("--onedir", command)
        self.assertIn("--windowed", command)
        self.assertIn(f"{Path('/tools/ffmpeg')}:video_tools", command)
        self.assertIn(f"{Path('/tools/ffprobe')}:video_tools", command)
        self.assertIn("--osx-bundle-identifier", command)
        self.assertIn(str(Path("/repo/run_app.py")), command)

    def test_windows_command_uses_semicolon_separator(self) -> None:
        command = build_app.build_app_pyinstaller_command(
            "App",
            Path("C:/repo/run_app.py"),
            ((Path("C:/tools/ffmpeg.exe"), "video_tools"),),
            Path("C:/out/dist"),
            Path("C:/out/build"),
            platform_name="win32",
        )

        self.assertIn(f"{Path('C:/tools/ffmpeg.exe')};video_tools", command)
        self.assertNotIn("--osx-bundle-identifier", command)

    def test_missing_runtime_preflight_refuses_to_build(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            def failing_preflight():
                raise build_app.BuildError("runtime module missing")

            code = build_app.build_app_main(
                [
                    "--output-dir",
                    str(Path(temporary) / "dist"),
                    "--work-dir",
                    str(Path(temporary) / "build"),
                ],
                preflight=failing_preflight,
            )

            self.assertEqual(code, 1)
            self.assertFalse((Path(temporary) / "dist" / "dist").exists())

    def test_unsupported_tools_refuse_to_build(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tools = Path(temporary) / "tools"
            tools.mkdir()
            for name in ("ffmpeg", "ffprobe"):
                (tools / f"{name}{_TOOL_SUFFIX}").write_bytes(b"binary")

            code = build_app.build_app_main(
                [
                    "--ffmpeg-bin",
                    str(tools),
                    "--output-dir",
                    str(Path(temporary) / "dist"),
                    "--work-dir",
                    str(Path(temporary) / "build"),
                ],
                preflight=lambda: {"ok": True},
                runner=fake_tool_runner(version="7.0.0"),
            )

            self.assertEqual(code, 1)

    def test_manifest_records_versions_hashes_and_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tool_file = Path(temporary) / "ffmpeg"
            tool_file.write_bytes(b"binary")
            digest = build_app.build_app_sha256(tool_file)
            report = converter_verify_tools("ffmpeg", "ffprobe", runner=fake_tool_runner())

            manifest = build_app.build_app_manifest(
                "App",
                "macos-app",
                Path(temporary) / "App.app",
                report,
                {"ffmpeg": digest, "ffprobe": digest},
                "LICENSE.txt",
                "2026-10-05T00:00:00Z",
            )
            payload = json.dumps(manifest, sort_keys=True)

            self.assertIn(digest, payload)
            self.assertEqual(manifest["tools"]["ffmpeg"]["version"], "8.1.2")  # type: ignore[index]
            self.assertEqual(
                manifest["policy"]["minimum_versions"]["ffmpeg"], "8.1.2"  # type: ignore[index]
            )
            self.assertIn("--self-test", payload)

    def test_store_notices_use_real_archive_and_omit_builder_path(self) -> None:
        """A 9.1 banner points to the upstream 9.1 tarball, with the full kit linked too."""
        data = {"tools": {"ffmpeg": {"version": "9.1.0", "banner": "ffmpeg version 9.1"}}}
        notices = build_app.build_app_notices(data, "Store package", Path("/Users/example/vendor"))
        self.assertIn("ffmpeg-9.1.tar.xz", notices)
        self.assertIn("support-files", notices)
        self.assertNotIn("/Users/", notices)

    def test_notices_derive_licence_from_build_configuration(self) -> None:
        report = converter_verify_tools(
            "ffmpeg", "ffprobe", runner=fake_tool_runner(configuration="--enable-gpl")
        )

        notices = build_app.build_app_notices(report, "Homebrew", None)

        self.assertIn("gpl=True", notices)
        self.assertIn("not assumed", notices)
        self.assertIn("https://ffmpeg.org/releases/ffmpeg-8.1.2.tar.xz", notices)

    def test_selected_runtime_notices_are_staged_without_altering_content(self) -> None:
        """The explicitly selected Mac notice is copied byte for byte."""

        source = (build_app.REPOSITORY_ROOT / "packaging" / "runtime-notices"
                  / "macos-0.5.0.txt")
        contents = build_app.build_app_read_runtime_notices(source)
        with tempfile.TemporaryDirectory() as temporary:
            name = build_app.build_app_stage_runtime_notices(Path(temporary), contents)
            staged = (Path(temporary) / name).read_bytes()
        self.assertEqual(staged, source.read_bytes())
        self.assertIn(b"Python 3.14.10", staged)
        self.assertIn(b"PyInstaller 6.22.3", staged)
        self.assertIn(b"OpenSSL 3.6.4", staged)
        self.assertIn(b"not a complete inventory", staged)
        self.assertIn(b"FFMPEG-LICENSE.txt", staged)

    def test_selected_runtime_notices_must_be_readable_nonempty_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "notices.txt"
            for data in (None, b"", b"  \n", b"\xff"):
                if data is not None:
                    path.write_bytes(data)
                with self.subTest(data=data), self.assertRaises(build_app.BuildError):
                    build_app.build_app_read_runtime_notices(path)

    def test_builder_stages_selected_notices_and_preserves_ffmpeg_notice(self) -> None:
        """Exercise the builder's packaging path with synthetic video tools."""

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            embedded = root / "dist" / "Fixture" / "_internal" / "video_tools"
            embedded.mkdir(parents=True)
            for name in ("ffmpeg", "ffprobe"):
                filename = f"{name}{_TOOL_SUFFIX}"
                (tools / filename).write_bytes(b"input-tool")
                (embedded / filename).write_bytes(b"embedded-tool")
            system_dll = embedded.parent / "ucrtbase.dll"
            system_dll.write_bytes(b"system runtime")
            ffmpeg_notice = root / "provider.txt"
            ffmpeg_notice.write_text("FFmpeg provider notice\n", encoding="utf-8")
            runtime_path = (build_app.REPOSITORY_ROOT / "packaging"
                            / "runtime-notices" / "macos-0.5.0.txt")
            simulated_platform = "win32" if os.name == "nt" else "linux"
            with mock.patch.object(sys, "platform", simulated_platform), mock.patch.object(
                build_app.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)
            ):
                code = build_app.build_app_main(
                    ["--name", "Fixture", "--store-managed",
                     "--ffmpeg-bin", str(tools), "--ffmpeg-license", str(ffmpeg_notice),
                     "--runtime-notices", str(runtime_path),
                     "--output-dir", str(root / "dist"), "--work-dir", str(root / "work")],
                    preflight=lambda: {"ok": True},
                    runner=fake_tool_runner(),
                )
            output = root / "dist" / "Fixture"
            self.assertEqual(code, 0)
            self.assertEqual(system_dll.exists(), simulated_platform != "win32")
            self.assertEqual((output / "FFMPEG-LICENSE.txt").read_bytes(), ffmpeg_notice.read_bytes())
            self.assertEqual((output / "RUNTIME-NOTICES.txt").read_bytes(), runtime_path.read_bytes())
            self.assertIn("Supplemental runtime notices: RUNTIME-NOTICES.txt",
                          (output / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8"))
            manifest = json.loads((output / "BUILD-MANIFEST.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["licenses"]["runtime_notices"], "RUNTIME-NOTICES.txt")

    def test_embedded_tool_verification_flags_missing_tools(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            problems = build_app.build_app_verify_embedded_tools(
                Path(temporary), {"ffmpeg": "abc", "ffprobe": "abc"}
            )

            self.assertEqual(len(problems), 2)


if __name__ == "__main__":
    unittest.main()
