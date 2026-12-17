"""Tests for Windows MSIX staging, manifest checks and MakeAppx invocation."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


WINDOWS_PACKAGING = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WINDOWS_PACKAGING))

import build_msix  # noqa: E402


class BuildMsixTests(unittest.TestCase):
    """Exercise identity policy, staging and the MakeAppx command boundary."""

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.bundle = self.root / "Mediatovideo Converter"
        (self.bundle / "_internal" / "video_tools").mkdir(parents=True)
        (self.bundle / "Mediatovideo Converter.exe").write_bytes(b"MZ main executable")
        (self.bundle / "_internal" / "STORE-MANAGED").write_text(
            "Store-managed distribution\n", encoding="utf-8"
        )
        (self.bundle / "_internal" / "video_tools" / "ffmpeg.exe").write_bytes(b"MZ ffmpeg")
        (self.bundle / "_internal" / "video_tools" / "ffprobe.exe").write_bytes(b"MZ ffprobe")
        (self.bundle / "_internal" / "python313.dll").write_bytes(b"dll payload")
        (self.bundle / "_internal" / "config.json").write_text('{"ok": true}\n', encoding="utf-8")
        (self.bundle / "_internal" / "noext").write_bytes(b"no extension")
        self.identity = build_msix.Identity(
            identity_name="12345Publisher.MediatovideoConverter",
            publisher="CN=12345678-1234-1234-1234-123456789abc",
            publisher_display_name="Northwind Studios",
            display_name="Mediatovideo Converter",
            description="Convert camera .media clips into videos.",
            version="0.4.3.0",
            architecture="x64",
            language="en-us",
            min_version="10.0.17763.0",
            max_version_tested="10.0.22000.0",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_placeholder_identity_is_refused(self) -> None:
        config = self.root / "partner-center.json"
        config.write_text(
            json.dumps(
                {
                    "identity_name": "REPLACE_WITH_IDENTITY",
                    "publisher": "CN=REPLACE_WITH_PUBLISHER",
                    "publisher_display_name": "REPLACE_WITH_DISPLAY_NAME",
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(build_msix.PackagingError):
            build_msix.load_identity(config)

    def test_real_identity_passes_and_requires_cn_publisher(self) -> None:
        self.assertFalse(build_msix.validate_identity(self.identity))
        for publisher in ("Northwind", "CN=", "CN=..."):
            bad = build_msix.Identity(**{**self.identity.__dict__, "publisher": publisher})
            self.assertTrue(build_msix.validate_identity(bad))

    def test_discovery_requires_store_marker(self) -> None:
        (self.bundle / "_internal" / "STORE-MANAGED").unlink()
        with self.assertRaisesRegex(build_msix.PackagingError, "STORE-MANAGED"):
            build_msix.discover_input_bundle(self.bundle)

    def test_stage_only_writes_manifest_payload_and_assets(self) -> None:
        output = self.root / "out" / "MediatovideoConverter.msix"
        report = build_msix.build_package(
            self.bundle,
            self.identity,
            output,
            stage_only=True,
        )
        staging = Path(report["staging"]["path"])
        self.assertEqual(report["mode"], "stage-only")
        self.assertIsNone(report["artifact"])
        self.assertFalse(report["makeappx_executed"])
        self.assertIn("pack /d", report["makeappx_command_line"])
        self.assertEqual(report["verification"]["status"], "passed")
        self.assertFalse(output.exists())
        self.assertTrue((staging / "AppxManifest.xml").is_file())
        self.assertTrue((staging / "_internal" / "STORE-MANAGED").is_file())
        self.assertTrue((staging / "_internal" / "video_tools" / "ffmpeg.exe").is_file())
        self.assertTrue((staging / "Assets" / "Square150x150Logo.png").is_file())
        self.assertTrue(Path(report["manifest_path"]).is_file())
        manifest = (staging / "AppxManifest.xml").read_text(encoding="utf-8")
        self.assertIn('Name="12345Publisher.MediatovideoConverter"', manifest)
        self.assertIn('Publisher="CN=12345678-1234-1234-1234-123456789abc"', manifest)
        self.assertIn('EntryPoint="Windows.FullTrustApplication"', manifest)
        self.assertIn('Name="runFullTrust"', manifest)

    def test_static_check_rejects_missing_manifest_asset(self) -> None:
        output = self.root / "out" / "MediatovideoConverter.msix"
        report = build_msix.build_package(
            self.bundle,
            self.identity,
            output,
            stage_only=True,
        )
        staging = Path(report["staging"]["path"])
        (staging / "Assets" / "Square44x44Logo.png").unlink()
        with self.assertRaisesRegex(build_msix.PackagingError, "Square44x44Logo"):
            build_msix.verify_staging(staging, self.identity)

    def test_existing_staging_is_only_replaced_when_owned(self) -> None:
        output = self.root / "out" / "test.msix"
        staging = output.parent / "test.staging"
        staging.mkdir(parents=True)
        (staging / "user-file.txt").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(build_msix.PackagingError, "ownership marker"):
            build_msix.build_package(self.bundle, self.identity, output, stage_only=True)
        self.assertTrue((staging / "user-file.txt").is_file())

    def test_makeappx_command_is_exact(self) -> None:
        makeappx = self.root / "sdk" / "makeappx.exe"
        staging = self.root / "stage"
        output = self.root / "out" / "app.msix"
        command = build_msix.makeappx_pack_command(staging, output, makeappx)
        self.assertEqual(
            command,
            [
                str(makeappx),
                "pack",
                "/d",
                str(staging),
                "/p",
                str(output),
                "/h",
                "SHA256",
                "/o",
            ],
        )

    def test_pack_requires_makeappx(self) -> None:
        output = self.root / "out" / "MediatovideoConverter.msix"
        with self.assertRaisesRegex(build_msix.PackagingError, "MakeAppx.exe"):
            build_msix.build_package(
                self.bundle,
                self.identity,
                output,
                stage_only=False,
                makeappx=self.root / "missing-makeappx.exe",
            )

    def test_version_normalization(self) -> None:
        self.assertEqual(build_msix.normalize_version("0.4.3"), "0.4.3.0")
        self.assertEqual(build_msix.normalize_version("1.2"), "1.2.0.0")
        self.assertEqual(build_msix.normalize_version("1.2.3.4"), "1.2.3.4")
        with self.assertRaises(build_msix.PackagingError):
            build_msix.normalize_version("1.2.3.4.5")


if __name__ == "__main__":
    unittest.main()
