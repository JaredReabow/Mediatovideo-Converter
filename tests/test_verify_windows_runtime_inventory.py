"""Verify Windows release inventory matching with synthetic package evidence."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import verify_windows_runtime_inventory as verifier  # noqa: E402


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class WindowsRuntimeVerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.qa_path = self.root / "qa.json"
        self.production_path = self.root / "production.json"
        self.package = self.root / "candidate.msix"
        self.qa_files = {
            "_internal/python314.dll": b"python runtime",
            "_internal/_tkinter.pyd": b"tk extension",
            "_internal/video_tools/ffmpeg.exe": b"ffmpeg",
            "_internal/video_tools/ffprobe.exe": b"ffprobe",
            "Mediatovideo Converter.exe": b"qa generated app",
            "_internal/base_library.zip": b"qa generated zip",
        }
        self.prod_files = dict(self.qa_files)
        self.prod_files["Mediatovideo Converter.exe"] = b"production generated app"
        self.prod_files["_internal/base_library.zip"] = b"production generated zip"
        self.qa_hash = ""

    def write_evidence(self) -> None:
        qa_doc = {"runtime_files": [{"payload": k, "sha256": digest(v)} for k, v in self.qa_files.items()]}
        self.qa_path.write_text(json.dumps(qa_doc), encoding="utf-8")
        self.qa_hash = digest(self.qa_path.read_bytes())
        self.prod_files["_internal/STORE-MANAGED"] = b"marker"
        with zipfile.ZipFile(self.package, "w") as archive:
            for path, data in self.prod_files.items():
                destination = self.stage / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                archive.writestr(path.replace(" ", "%20"), data)
        entries = [{"path": k, "size": len(v), "sha256": digest(v)} for k, v in self.prod_files.items()
                   if k.lower().endswith((".dll", ".pyd", ".exe"))]
        self.production_path.write_text(json.dumps({"package_sha256": digest(self.package.read_bytes()),
                                                    "files": entries}), encoding="utf-8")

    def verify(self) -> int:
        return verifier.windows_runtime_verify(self.qa_path, self.qa_hash, self.production_path,
                                               self.package, self.stage)

    def test_generated_variance_is_allowed_but_actual_stage_bytes_are_verified(self) -> None:
        self.write_evidence()
        self.assertEqual(self.verify(), 4)
        (self.stage / "_internal/base_library.zip").write_bytes(b"tampered")
        with self.assertRaises(verifier.WindowsRuntimeVerificationError):
            self.verify()

    def test_reference_digest_is_required_before_comparison(self) -> None:
        self.write_evidence()
        self.qa_hash = "0" * 64
        with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "QA inventory SHA-256 mismatch"):
            self.verify()

    def test_native_additions_removals_and_hash_changes_fail(self) -> None:
        for change in ("add", "remove", "alter", "case"):
            with self.subTest(change=change):
                original = dict(self.prod_files)
                if change == "add":
                    self.prod_files["_internal/new.dll"] = b"new"
                elif change == "remove":
                    del self.prod_files["_internal/python314.dll"]
                elif change == "alter":
                    self.prod_files["_internal/python314.dll"] = b"changed"
                else:
                    self.prod_files["_internal/Python314.dll"] = self.prod_files.pop("_internal/python314.dll")
                self.write_evidence()
                with self.assertRaises(verifier.WindowsRuntimeVerificationError):
                    self.verify()
                self.prod_files = original

    def test_unexpected_executables_and_zips_are_refused(self) -> None:
        for name in ("_internal/other.exe", "_internal/other.zip"):
            with self.subTest(name=name):
                self.prod_files[name] = b"unexpected"
                self.write_evidence()
                with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "Unexpected executable or ZIP"):
                    self.verify()
                del self.prod_files[name]

    def test_missing_generated_files_and_bad_package_pin_fail(self) -> None:
        for name in ("Mediatovideo Converter.exe", "_internal/base_library.zip"):
            with self.subTest(name=name):
                original = self.prod_files.pop(name)
                self.write_evidence()
                with self.assertRaises(verifier.WindowsRuntimeVerificationError):
                    self.verify()
                self.prod_files[name] = original
        self.write_evidence()
        document = json.loads(self.production_path.read_text())
        document["package_sha256"] = "0" * 64
        self.production_path.write_text(json.dumps(document))
        with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "Production package SHA-256"):
            self.verify()

    def test_bad_paths_case_collisions_and_invalid_digests_fail_safely(self) -> None:
        self.write_evidence()
        original = json.loads(self.production_path.read_text())
        for name in ("../secret.dll", "/absolute.dll", "C:/secret.dll", "nested\\secret.dll",
                     "nested/%2e%2e/secret.dll", "nested/./secret.dll", "nested//secret.dll"):
            with self.subTest(name=name):
                document = json.loads(json.dumps(original))
                document["files"][0]["path"] = name
                self.production_path.write_text(json.dumps(document))
                with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "Invalid inventory path") as error:
                    self.verify()
                self.assertNotIn(name, str(error.exception))
        document = json.loads(json.dumps(original))
        entry = dict(document["files"][0])
        entry["path"] = entry["path"].upper()
        document["files"].append(entry)
        self.production_path.write_text(json.dumps(document))
        with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "case-colliding"):
            self.verify()
        document = json.loads(json.dumps(original))
        document["files"][0]["sha256"] = "bad"
        self.production_path.write_text(json.dumps(document))
        with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "Invalid inventory SHA-256"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
