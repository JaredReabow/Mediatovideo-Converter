"""Verify Windows release inventory matching with synthetic package evidence."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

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
        self.bundle = self.root / "bundle"
        self.bundle.mkdir()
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
        qa_doc = {"runtime_files": [{"payload": k, "sha256": digest(v)} for k, v in self.qa_files.items()
                                   if k not in ("Mediatovideo Converter.exe", "_internal/base_library.zip")]}
        self.qa_path.write_text(json.dumps(qa_doc), encoding="utf-8")
        self.qa_hash = digest(self.qa_path.read_bytes())
        self.prod_files["_internal/STORE-MANAGED"] = b"marker"
        with zipfile.ZipFile(self.package, "w") as archive:
            for path, data in self.prod_files.items():
                destination = self.stage / path
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(data)
                bundle_copy = self.bundle / path
                bundle_copy.parent.mkdir(parents=True, exist_ok=True)
                bundle_copy.write_bytes(data)
                archive.writestr(path.replace(" ", "%20"), data)
        entries = [{"path": k, "size": len(v), "sha256": digest(v)} for k, v in self.prod_files.items()
                   if k.lower().endswith((".dll", ".pyd", ".exe"))]
        self.production_path.write_text(json.dumps({"package_sha256": digest(self.package.read_bytes()),
                                                    "files": entries}), encoding="utf-8")

    def verify(self) -> int:
        with mock.patch.object(verifier.build_msix, "inspect_package", return_value={"status": "passed"}):
            return verifier.windows_runtime_verify(self.qa_path, self.qa_hash, self.production_path,
                                                   self.package, self.stage, self.bundle)

    def test_generated_variance_from_qa_is_allowed_but_all_candidate_copies_must_match(self) -> None:
        self.write_evidence()
        self.assertEqual(self.verify(), 4)
        (self.stage / "_internal/base_library.zip").write_bytes(b"tampered")
        with self.assertRaises(verifier.WindowsRuntimeVerificationError):
            self.verify()
        (self.stage / "_internal/base_library.zip").write_bytes(self.prod_files["_internal/base_library.zip"])
        for path in ("Mediatovideo Converter.exe", "_internal/base_library.zip"):
            bundle_path = self.bundle / path
            bundle_path.write_bytes(b"tampered")
            with self.subTest(path=path), self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "frozen bundle"):
                self.verify()
            bundle_path.write_bytes(self.prod_files[path])

    def test_missing_or_unsafe_bundle_root_fails(self) -> None:
        self.write_evidence()
        bundle_zip = self.bundle / "_internal/base_library.zip"
        bundle_zip.unlink()
        with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "missing or empty"):
            self.verify()
        bundle_zip.write_bytes(self.prod_files["_internal/base_library.zip"])
        with mock.patch.object(Path, "is_junction", lambda path: path.name == "_internal"):
            with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "unsafe"):
                self.verify()

    def test_existing_package_inspector_is_required(self) -> None:
        self.write_evidence()
        with mock.patch.object(verifier.build_msix, "inspect_package", side_effect=verifier.build_msix.PackagingError("unsafe")) as inspect:
            with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "package evidence"):
                verifier.windows_runtime_verify(self.qa_path, self.qa_hash, self.production_path,
                                                self.package, self.stage, self.bundle)
            inspect.assert_called_once_with(self.package)

    def test_real_trusted_baseline_is_pinned_and_drives_24_file_gate(self) -> None:
        data = verifier.TRUSTED_QA_BASELINE_PATH.read_bytes()
        self.assertEqual(digest(data), verifier.TRUSTED_QA_BASELINE_SHA256)
        baseline = json.loads(data)
        self.assertEqual(baseline["qa_run"], "53324894671")
        self.assertEqual(baseline["source_inventory_sha256"], "dc323e6746bfa2a47e572967678db3951ca4ac18b90b7aeacdcb2e7318b87771")
        native = verifier.windows_runtime_inventory_entries(baseline, "runtime_files", "payload")
        self.assertEqual(len(native), 24)
        self.assertFalse(any("vcruntime" in path.lower() for path in native))
        actual = {**native, "Mediatovideo Converter.exe": digest(b"app"), "_internal/base_library.zip": digest(b"zip")}
        actual_doc = {"package_sha256": "b" * 64,
                      "runtime_files": [{"payload": path, "sha256": sha} for path, sha in actual.items()]}
        production = {"package_sha256": "b" * 64,
                      "files": [{"path": path, "sha256": sha} for path, sha in actual.items()
                                if path != "_internal/base_library.zip"]}
        self.production_path.write_text(json.dumps(production))
        with mock.patch.object(verifier.build_msix, "inspect_package", return_value={"status": "passed"}), mock.patch.object(
            verifier, "windows_inventory_package", return_value=actual_doc
        ), mock.patch.object(verifier, "windows_runtime_checked_hash", side_effect=lambda root, path: actual[path]):
            self.assertEqual(verifier.windows_runtime_verify_candidate(self.production_path, self.package, self.stage, self.bundle), 24)
        bad_baseline = self.root / "tampered.json"
        bad_baseline.write_bytes(data + b" ")
        with mock.patch.object(verifier, "TRUSTED_QA_BASELINE_PATH", bad_baseline):
            with self.assertRaisesRegex(verifier.WindowsRuntimeVerificationError, "QA inventory SHA-256 mismatch"):
                verifier.windows_runtime_verify_candidate(self.production_path, self.package, self.stage, self.bundle)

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
