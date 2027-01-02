"""Tests for Windows MSIX staging, manifest checks and MakeAppx invocation."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest import mock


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
        (self.bundle / "_internal" / "VCRUNTIME140.dll").write_bytes(b"vc runtime 1")
        (self.bundle / "_internal" / "VCRUNTIME140_1.dll").write_bytes(b"vc runtime 2")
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
        self.assertIn('Name="Microsoft.VCLibs.140.00.UWPDesktop"', manifest)
        self.assertIn('Publisher="CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US"', manifest)
        self.assertIn('MinVersion="14.0.33728.0"', manifest)
        for name in ("VCRUNTIME140.dll", "VCRUNTIME140_1.dll"):
            self.assertFalse((staging / "_internal" / name).exists())
            self.assertTrue((self.bundle / "_internal" / name).is_file())
        self.assertEqual((staging / "_internal" / "python313.dll").read_bytes(), b"dll payload")

    def test_x64_framework_staging_rejects_missing_empty_or_junction_runtime(self) -> None:
        runtime = self.bundle / "_internal" / "VCRUNTIME140.dll"
        runtime.unlink()
        with self.assertRaisesRegex(build_msix.PackagingError, "both expected VCRUNTIME"):
            build_msix.build_package(self.bundle, self.identity, self.root / "out/test.msix", stage_only=True)
        runtime.write_bytes(b"")
        with self.assertRaisesRegex(build_msix.PackagingError, "unsafe or empty"):
            build_msix.build_package(self.bundle, self.identity, self.root / "out/test.msix", stage_only=True)
        runtime.write_bytes(b"original")
        original_junction = Path.is_junction
        with mock.patch.object(Path, "is_junction", lambda path: path.name == runtime.name or original_junction(path)):
            with self.assertRaisesRegex(build_msix.PackagingError, "junction"):
                build_msix.build_package(self.bundle, self.identity, self.root / "out/test.msix", stage_only=True)
        self.assertEqual(runtime.read_bytes(), b"original")

    def test_unverified_architecture_refused_without_touching_source(self) -> None:
        for architecture in ("x86", "arm64"):
            with self.subTest(architecture=architecture), self.assertRaisesRegex(build_msix.PackagingError, "only for x64"):
                build_msix.build_package(self.bundle, replace(self.identity, architecture=architecture),
                                         self.root / "out/test.msix", stage_only=True)
        self.assertTrue((self.bundle / "_internal/VCRUNTIME140.dll").is_file())

    def test_marked_staging_cannot_contain_or_overlap_source(self) -> None:
        staging = self.root / "owned-stage"
        source = staging / "source-bundle"
        shutil.copytree(self.bundle, source)
        marker = self.root / "owned-stage.owned-by-build-msix"
        marker.write_text("owned", encoding="utf-8")
        before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
        bundle = build_msix.discover_input_bundle(source)
        with self.assertRaisesRegex(build_msix.PackagingError, "must not overlap"):
            build_msix.create_staging(bundle, self.identity, staging)
        self.assertEqual({p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}, before)
        self.assertTrue(marker.is_file())
        with self.assertRaisesRegex(build_msix.PackagingError, "must not overlap"):
            build_msix.create_staging(bundle, self.identity, source)
        with self.assertRaisesRegex(build_msix.PackagingError, "must not overlap"):
            build_msix.create_staging(bundle, self.identity, source / "inside")
        self.assertTrue(all((source / path).read_bytes() == data for path, data in before.items()))

    def test_input_rejects_private_runtime_outside_expected_locations(self) -> None:
        for relative in ("VCRUNTIME140.dll", "_internal/nested/vcruntime140_1.DLL"):
            with self.subTest(relative=relative):
                unwanted = self.bundle / relative
                unwanted.parent.mkdir(parents=True, exist_ok=True)
                unwanted.write_bytes(b"do not remove")
                with self.assertRaisesRegex(build_msix.PackagingError, "outside its expected input location"):
                    build_msix.discover_input_bundle(self.bundle)
                self.assertEqual(unwanted.read_bytes(), b"do not remove")
                unwanted.unlink()

    def test_staging_rejects_changed_or_duplicate_framework_dependency_and_private_runtime(self) -> None:
        report = build_msix.build_package(self.bundle, self.identity, self.root / "out/test.msix", stage_only=True)
        staging = Path(report["staging"]["path"])
        manifest_path = staging / "AppxManifest.xml"
        manifest = manifest_path.read_text(encoding="utf-8")
        for changed in (manifest.replace('MinVersion="14.0.33728.0"', 'MinVersion="14.0.0.0"'),
                        manifest.replace("    <PackageDependency", "    <PackageDependency Name=\"Microsoft.VCLibs.140.00.UWPDesktop\" />\n    <PackageDependency")):
            with self.subTest(changed=changed != manifest):
                manifest_path.write_text(changed, encoding="utf-8")
                with self.assertRaisesRegex(build_msix.PackagingError, "VCLibs framework"):
                    build_msix.verify_staging(staging, self.identity)
        manifest_path.write_text(manifest, encoding="utf-8")
        for relative in ("vcruntime140.DLL", "_internal/nested/VCRUNTIME140_1.dll"):
            unwanted = staging / relative
            unwanted.parent.mkdir(parents=True, exist_ok=True)
            unwanted.write_bytes(b"unexpected")
            with self.subTest(relative=relative), self.assertRaisesRegex(build_msix.PackagingError, "private VCRUNTIME"):
                build_msix.verify_staging(staging, self.identity)
            unwanted.unlink()

    def test_package_inspection_checks_framework_and_rejects_private_runtime(self) -> None:
        report = build_msix.build_package(self.bundle, self.identity, self.root / "out/test.msix", stage_only=True)
        staging = Path(report["staging"]["path"])
        package = self.root / "fixture.msix"
        def write_package(*, private_runtime=None, bad_dependency=False, bad_architecture=False):
            with zipfile.ZipFile(package, "w") as archive:
                for path in staging.rglob("*"):
                    if not path.is_file():
                        continue
                    relative = path.relative_to(staging).as_posix().replace(" ", "%20")
                    data = path.read_bytes()
                    if bad_dependency and relative == "AppxManifest.xml":
                        data = data.replace(b'14.0.33728.0', b'14.0.0.0')
                    if bad_architecture and relative == "AppxManifest.xml":
                        data = data.replace(b'ProcessorArchitecture="x64"', b'ProcessorArchitecture="arm64"')
                    archive.writestr(relative, data)
                if private_runtime:
                    archive.writestr(private_runtime, b"unexpected")
        write_package()
        self.assertEqual(build_msix.inspect_package(package, self.identity)["status"], "passed")
        for private_runtime in ("VCRUNTIME140.DLL", "_INTERNAL/nested/vcruntime140_1.dll"):
            write_package(private_runtime=private_runtime)
            with self.subTest(private_runtime=private_runtime), self.assertRaisesRegex(build_msix.PackagingError, "private VCRUNTIME"):
                build_msix.inspect_package(package, self.identity)
        write_package(bad_dependency=True)
        with self.assertRaisesRegex(build_msix.PackagingError, "VCLibs framework"):
            build_msix.inspect_package(package, self.identity)
        write_package(bad_architecture=True)
        with self.assertRaisesRegex(build_msix.PackagingError, "verified x64 architecture"):
            build_msix.inspect_package(package)

    def test_qa_and_candidate_workflows_inspect_separately_packed_msix(self) -> None:
        workflows = WINDOWS_PACKAGING.parents[1] / ".github/workflows"
        for name, argument in (("windows-runtime-qa.yml", 'Path(os.environ["QA_ROOT"]) / "qa.msix"'),
                               ("windows-store-candidate.yml", 'Path(os.environ["MSIX_OUT"])')):
            content = (workflows / name).read_text(encoding="utf-8")
            with self.subTest(workflow=name):
                self.assertIn(f"build_msix.inspect_package({argument})", content)
                self.assertGreater(content.index("build_msix.inspect_package("), content.index("& $makeappx.FullName pack"))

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
