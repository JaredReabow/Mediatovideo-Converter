"""Offline tests for public-safe Windows SDK and PE import evidence."""

from __future__ import annotations

import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import quoteattr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import windows_framework_evidence as evidence  # noqa: E402


class WindowsFrameworkEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.internal = self.root / "private" / "_internal"
        self.internal.mkdir(parents=True)
        self.manifest = self.root / "Program Files (x86)" / evidence._MANIFEST
        self.manifest.parent.mkdir(parents=True)
        identity = "Name = Microsoft.VCLibs.140.00.UWPDesktop, MinVersion = 14.0.33728.0, Publisher = 'CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US', ProcessorArchitecture = x64"
        self.manifest.write_text(f"<FileList FrameworkIdentity-Retail={quoteattr(identity)}/>", encoding="utf-8")
        for name in ("python314.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll", "_ssl.pyd",
                     "select.pyd", "unicodedata.pyd", "tcl90.dll", "libcrypto-3.dll"):
            (self.internal / name).write_bytes(b"synthetic-PE")
        (self.internal.parent / "Mediatovideo Converter.exe").write_bytes(b"synthetic-PE")
        tools = self.internal / "video_tools"
        tools.mkdir()
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            (tools / name).write_bytes(b"synthetic-PE")

    @staticmethod
    def pefile() -> types.SimpleNamespace:
        entry = types.SimpleNamespace(dll=b"VCRUNTIME140.dll", imports=[
            types.SimpleNamespace(name=b"memcpy", ordinal=None),
            types.SimpleNamespace(name=None, ordinal=7),
        ])
        ignored = types.SimpleNamespace(dll=b"KERNEL32.dll", imports=[
            types.SimpleNamespace(name=b"NonPublicSymbol", ordinal=None),
        ])
        delayed = types.SimpleNamespace(dll=b"MSVCP140.dll", imports=[
            types.SimpleNamespace(name=b"DelayedSymbol", ordinal=None),
        ])
        pe = types.SimpleNamespace(DIRECTORY_ENTRY_IMPORT=[entry, ignored], DIRECTORY_ENTRY_DELAY_IMPORT=[delayed],
                                   parse_data_directories=lambda **kwargs: None, close=lambda: None)
        return types.SimpleNamespace(PE=lambda *args, **kwargs: pe,
                                     DIRECTORY_ENTRY={"IMAGE_DIRECTORY_ENTRY_IMPORT": 1,
                                                      "IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT": 13})

    def test_identity_is_copied_from_real_attribute_and_manifest_hash(self) -> None:
        result = evidence.windows_framework_manifest(self.root / "Program Files (x86)")
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["sha256"], hashlib.sha256(self.manifest.read_bytes()).hexdigest())
        self.assertEqual(result["source_label"], "windows-sdk-vclibs-desktop-14.0")
        self.assertEqual(result["identity"], {
            "name": "Microsoft.VCLibs.140.00.UWPDesktop", "min_version": "14.0.33728.0",
            "publisher": "CN=Microsoft Corporation, O=Microsoft Corporation, L=Redmond, S=Washington, C=US",
            "architecture": "x64",
        })
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_manifest_missing_or_bad_identity_is_marked_unavailable(self) -> None:
        self.manifest.unlink()
        result = evidence.windows_framework_manifest(self.root / "Program Files (x86)")
        self.assertEqual(result["reason"], "sdk-manifest-missing")
        self.manifest.write_text('<FileList FrameworkIdentity-Retail="Name=unknown"/>')
        result = evidence.windows_framework_manifest(self.root / "Program Files (x86)")
        self.assertEqual(result["reason"], "sdk-manifest-invalid")
        self.assertNotIn("identity", result)

    def test_import_names_and_ordinals_are_hashed_and_sanitised(self) -> None:
        with mock.patch.dict(sys.modules, {"pefile": self.pefile()}):
            result = evidence.windows_framework_pe_imports(self.internal)
        self.assertEqual(result["status"], "available")
        self.assertEqual(len(result["files"]), 11)
        paths = {item["payload"] for item in result["files"]}
        for path in ("Mediatovideo Converter.exe", "_internal/select.pyd", "_internal/unicodedata.pyd",
                     "_internal/tcl90.dll", "_internal/libcrypto-3.dll", "_internal/video_tools/ffmpeg.exe"):
            self.assertIn(path, paths)
        for item in result["files"]:
            self.assertEqual(item["sha256"], hashlib.sha256(b"synthetic-PE").hexdigest())
            self.assertEqual(item["imports"], [
                {"dll": "MSVCP140.dll", "delay_load": True, "symbols": ["DelayedSymbol"]},
                {"dll": "VCRUNTIME140.dll", "delay_load": False, "symbols": ["memcpy", "ordinal:7"]},
            ])
        self.assertNotIn("NonPublicSymbol", json.dumps(result))
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_missing_files_and_bad_imports_are_not_reported_as_available(self) -> None:
        (self.internal / "VCRUNTIME140.dll").unlink()
        with mock.patch.dict(sys.modules, {"pefile": self.pefile()}):
            result = evidence.windows_framework_pe_imports(self.internal)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["missing_required"], ["_internal/vcruntime140.dll"])
        fake = self.pefile()
        fake.PE().DIRECTORY_ENTRY_IMPORT[0].dll = b"C:\\private\\secret.dll"
        with mock.patch.dict(sys.modules, {"pefile": fake}):
            result = evidence.windows_framework_pe_imports(self.internal)
        self.assertEqual(result["reason"], "pe-import-read-failed")
        self.assertNotIn("secret", json.dumps(result))

    def test_pefile_unavailable_is_reported_without_invented_imports(self) -> None:
        with mock.patch.dict(sys.modules, {"pefile": None}):
            result = evidence.windows_framework_pe_imports(self.internal)
        self.assertEqual(result, {"status": "unavailable", "reason": "pefile-unavailable", "files": []})

    def test_missing_python_extensions_are_explicitly_reported(self) -> None:
        for item in self.internal.glob("*.pyd"):
            item.unlink()
        with mock.patch.dict(sys.modules, {"pefile": self.pefile()}):
            result = evidence.windows_framework_pe_imports(self.internal)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["missing_required"], ["_internal/*.pyd"])

    def test_json_log_frames_roundtrip_without_paths(self) -> None:
        output = self.root / "evidence.json"
        args = ["framework", "--internal", str(self.internal), "--output", str(output), "--emit-log"]
        log = io.StringIO()
        with mock.patch.object(sys, "argv", args), mock.patch.dict(
            sys.modules, {"pefile": self.pefile()}
        ), mock.patch.dict(evidence.os.environ, {"ProgramFiles(x86)": str(self.root / "Program Files (x86)")}), redirect_stdout(log):
            self.assertEqual(evidence.windows_framework_main(), 0)
        parts = [line.split(" ", 2)[2] for line in log.getvalue().splitlines()
                 if line.startswith("MEDIATOVIDEO_FRAMEWORK_CHUNK ")]
        self.assertEqual(base64.b64decode("".join(parts), validate=True), output.read_bytes())
        self.assertIn(hashlib.sha256(output.read_bytes()).hexdigest(), log.getvalue())
        self.assertNotIn(str(self.root), log.getvalue())


if __name__ == "__main__":
    unittest.main()
