"""Tests for the metadata-only Windows runtime inventory."""

from __future__ import annotations

import importlib.util
import base64
from contextlib import redirect_stdout
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "inventory_windows_runtime.py"
spec = importlib.util.spec_from_file_location("windows_inventory", SCRIPT)
inventory = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(inventory)


class WindowsRuntimeInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.origin = self.root / "private-path" / "python"
        self.origin.mkdir(parents=True)
        self.package = self.root / "fixture.msix"
        self.files = {
            "_internal/STORE-MANAGED": b"marker",
            "_internal/tcl90.dll": b"same library",
            "_internal/python314.dll": b"unmatched library",
            "Mediatovideo Converter.exe": b"packaged program",
            "RUNTIME-NOTICES.txt": b"provisional notice",
            "FFMPEG-LICENSE.txt": b"provider notice",
            "BUILD-MANIFEST.json": json.dumps({
                "application": {"version": "0.5.1"}, "distribution": "store",
            }).encode(),
        }
        (self.origin / "tcl90.dll").write_bytes(b"same library")

    def write_package(self) -> None:
        with zipfile.ZipFile(self.package, "w") as archive:
            for name, data in self.files.items():
                dest = self.stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                archive.writestr(name.replace(" ", "%20"), data)

    def test_inventory_checks_payload_and_redacts_origin_paths(self) -> None:
        self.write_package()
        result = inventory.windows_inventory_package(self.package, self.stage, {"python": self.origin})
        files = {item["payload"]: item for item in result["runtime_files"]}
        self.assertEqual(files["_internal/tcl90.dll"]["matching_origin_labels"], ["python"])
        self.assertEqual(files["_internal/python314.dll"]["matching_origin_labels"], [])
        self.assertIn("Mediatovideo Converter.exe", files)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual(len(result["package_sha256"]), 64)

    def test_sdk_ucrt_discovery_and_hash_matching_are_scoped(self) -> None:
        redist = self.root / "Program Files (x86)" / "Windows Kits" / "10" / "Redist"
        versioned = redist / "10.0.26100.0" / "ucrt" / "DLLs" / "x64"
        unversioned = redist / "ucrt" / "DLLs" / "x64"
        x86 = redist / "10.0.26100.0" / "ucrt" / "DLLs" / "x86"
        other = redist / "personal-name" / "ucrt" / "DLLs" / "x64"
        for directory in (versioned, unversioned, x86, other):
            directory.mkdir(parents=True)
        (versioned / "tcl90.dll").write_bytes(b"same library")
        (unversioned / "tcl90.dll").write_bytes(b"different library")
        (x86 / "python314.dll").write_bytes(b"unmatched library")
        (other / "python314.dll").write_bytes(b"unmatched library")
        roots = inventory.windows_inventory_sdk_ucrt_roots(self.root / "Program Files (x86)")
        self.assertEqual(set(roots), {"sdk-ucrt-unversioned", "sdk-ucrt-10-0-26100-0"})
        self.write_package()
        result = inventory.windows_inventory_package(self.package, self.stage, roots)
        files = {item["payload"]: item for item in result["runtime_files"]}
        self.assertEqual(files["_internal/tcl90.dll"]["matching_origin_labels"], ["sdk-ucrt-10-0-26100-0"])
        self.assertEqual(files["_internal/python314.dll"]["matching_origin_labels"], [])
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertEqual(inventory.windows_inventory_sdk_ucrt_roots(self.root / "missing"), {})

    def test_inventory_rejects_differences_and_unsafe_archives(self) -> None:
        self.write_package()
        (self.stage / "_internal/tcl90.dll").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "does not match"):
            inventory.windows_inventory_package(self.package, self.stage, {"python": self.origin})
        for entry in ("../secret.dll", "AppxSignature.p7x", "_INTERNAL/tcl90.dll"):
            self.write_package()
            with zipfile.ZipFile(self.package, "a") as archive:
                archive.writestr(entry, b"x")
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                inventory.windows_inventory_package(self.package, self.stage, {"python": self.origin})

    def test_main_verifies_notice_bytes_and_records_runtime_versions(self) -> None:
        self.write_package()
        runtime = self.root / "runtime.txt"
        ffmpeg = self.root / "ffmpeg.txt"
        runtime.write_bytes(self.files["RUNTIME-NOTICES.txt"])
        ffmpeg.write_bytes(self.files["FFMPEG-LICENSE.txt"])
        output = self.root / "result.json"
        sdk = self.root / "sdk" / "Windows Kits" / "10" / "Redist" / "ucrt" / "DLLs" / "x64"
        sdk.mkdir(parents=True)
        (sdk / "tcl90.dll").write_bytes(b"same library")
        argv = ["inventory", "--package", str(self.package), "--stage", str(self.stage),
                "--origin", f"python={self.origin}", "--runtime-notices", str(runtime),
                "--ffmpeg-notices", str(ffmpeg), "--output", str(output), "--emit-log", "--discover-sdk-ucrt"]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(
            inventory, "windows_inventory_environment", return_value={"python": "3.14.8"}
        ), mock.patch.dict(inventory.os.environ, {"ProgramFiles(x86)": str(self.root / "sdk")}):
            log = io.StringIO()
            with redirect_stdout(log):
                inventory.windows_inventory_main()
            self.assertEqual(json.loads(output.read_text())["runtime_environment"]["python"], "3.14.8")
            self.assertEqual(json.loads(output.read_text())["sdk_ucrt_searched_labels"], ["sdk-ucrt-unversioned"])
            self.assertNotIn(str(self.root), log.getvalue())
            chunks = [line.split(" ", 2)[2] for line in log.getvalue().splitlines()
                      if line.startswith("MEDIATOVIDEO_INVENTORY_CHUNK ")]
            self.assertEqual(base64.b64decode("".join(chunks), validate=True), output.read_bytes())
            runtime.write_text("changed")
            with self.assertRaisesRegex(ValueError, "runtime notices"):
                inventory.windows_inventory_main()

    def test_log_frames_round_trip_with_order_and_digest(self) -> None:
        data = json.dumps({"metadata": "a" * 7000}).encode("utf-8")
        lines = inventory.windows_inventory_log_lines(data)
        digest = hashlib.sha256(data).hexdigest()
        chunks = lines[1:-1]
        self.assertGreater(len(chunks), 1)
        self.assertEqual(lines[0], f"MEDIATOVIDEO_INVENTORY_BEGIN sha256={digest} bytes={len(data)} chunks={len(chunks)}")
        self.assertEqual(lines[-1], f"MEDIATOVIDEO_INVENTORY_END sha256={digest}")
        encoded = []
        for index, line in enumerate(chunks, 1):
            prefix, number, chunk = line.split(" ")
            self.assertEqual(prefix, "MEDIATOVIDEO_INVENTORY_CHUNK")
            self.assertEqual(number, f"{index}/{len(chunks)}")
            encoded.append(chunk)
        self.assertEqual(base64.b64decode("".join(encoded), validate=True), data)

    def test_workflow_is_isolated_and_logs_metadata_without_artifacts(self) -> None:
        workflow = (ROOT / ".github/workflows/windows-runtime-qa.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("  push:\n    branches:\n      - codex/windows-inventory-0.5.1\n", workflow)
        self.assertIn("github.event_name == 'push'", workflow)
        self.assertIn("github.event.repository.private == false", workflow)
        self.assertIn("refs/heads/codex/windows-inventory-0.5.1", workflow)
        self.assertIn("FOR CANDIDATE TESTING ONLY", workflow)
        self.assertIn("/runtime-inventory.json", workflow)
        self.assertIn("--emit-log", workflow)
        self.assertIn("--discover-sdk-ucrt", workflow)
        self.assertNotIn("upload-artifact", workflow)
        self.assertNotIn("runner.temp", workflow)
        self.assertIn("$env:GITHUB_ENV", workflow)
        self.assertIn("IsNullOrWhiteSpace($env:QA_ROOT)", workflow)
        self.assertIn("Remove QA scratch files", workflow)


if __name__ == "__main__":
    unittest.main()
