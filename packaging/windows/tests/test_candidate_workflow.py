"""Exercise the Windows candidate's package evidence against synthetic MSIX data."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/windows-store-candidate.yml"


def workflow_python_step(name: str) -> str:
    """Extract a Python-shell step so its real script can be run locally."""
    text = WORKFLOW.read_text(encoding="utf-8")
    section = text.split(f"      - name: {name}\n", 1)[1].split("\n      - name:", 1)[0]
    script = section.split("        run: |\n", 1)[1]
    return "\n".join(line[10:] for line in script.splitlines() if line.startswith("          ")) + "\n"


class CandidateWorkflowTests(unittest.TestCase):
    """Verify the candidate guards, notice checks and encrypted evidence input."""

    def test_partner_center_example_uses_project_version(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        example = json.loads((ROOT / "packaging/windows/partner-center.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["version"], project["project"]["version"])

    def test_candidate_guards_and_encrypted_inventory(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("branches: [codex/windows-store-candidate-0.5.1]", text)
        self.assertIn("github.event.repository.private == false", text)
        self.assertIn("refs/heads/codex/windows-store-candidate-0.5.1", text)
        self.assertIn("runs-on: windows-latest", text)
        # The release's corresponding-source asset must be checked before the ZIP download.
        source_check = text.index('Missing corresponding source asset')
        self.assertLess(text.index('gh release view $env:FFMPEG_RELEASE_TAG'), source_check)
        self.assertLess(source_check, text.index('gh release download $env:FFMPEG_RELEASE_TAG'))
        self.assertIn("$encrypted $env:MSIX_OUT \"evidence/windows-payload-inventory.json\"", text)
        self.assertNotIn("            evidence/windows-payload-inventory.json\n", text)
        gate = text.index("      - name: Verify candidate against the pinned QA runtime")
        self.assertLess(text.index('Path("evidence/windows-payload-inventory.json").write_text'), gate)
        self.assertLess(gate, text.index("      - name: Check the unsigned package with Defender"))
        self.assertLess(gate, text.index("      - name: Encrypt and test transient MSIX transport"))
        gate_script = workflow_python_step("Verify candidate against the pinned QA runtime")
        self.assertIn("verifier.windows_runtime_verify_candidate(", gate_script)
        self.assertIn('package.with_suffix(".staging"), Path(os.environ["BUNDLE"])', gate_script)
        for name in ("Validate candidate version and runtime notice input", "Run the frozen application self-test with PATH cleared", "Check the actual MSIX identity, payload, architecture and tool hashes", "Verify candidate against the pinned QA runtime"):
            compile(workflow_python_step(name), name, "exec")

    def test_version_and_notice_input_guard(self):
        script = workflow_python_step("Validate candidate version and runtime notice input")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "mediatovideo_converter").mkdir()
            (root / "mediatovideo_converter/__init__.py").write_text('__version__ = "0.5.1"\n')
            (root / "pyproject.toml").write_text('[project]\nversion = "0.5.1"\n')
            notice = root / "runtime.txt"
            env = {**os.environ, "APP_VERSION": "0.5.1", "WINDOWS_RUNTIME_NOTICES": str(notice)}
            # Actions writes shell: python steps to a temporary script outside the checkout.
            runner_script = root.parent / (root.name + "-runner.py")
            self.addCleanup(runner_script.unlink, missing_ok=True)
            runner_script.write_text(script)
            def run_guard():
                return subprocess.run([sys.executable, str(runner_script)], cwd=root, env=env, capture_output=True, text=True)
            self.assertIn("Missing or empty Windows runtime notices", run_guard().stderr)
            provisional = ROOT / "packaging/runtime-notices/windows-0.5.1-candidate.txt"
            notice.write_bytes(provisional.read_bytes())
            self.assertIn("Provisional testing-only Windows notices cannot be used", run_guard().stderr)
            notice.write_text("runtime notice\n")
            self.assertEqual(run_guard().returncode, 0)
            (root / "pyproject.toml").write_text('[project]\nversion = "0.5.0"\n')
            self.assertIn("Candidate version mismatch", run_guard().stderr)

    def test_inventory_hashes_packaged_files_and_rejects_wrong_notices(self):
        """Run the workflow verifier with an unsigned synthetic x64 package."""
        script = workflow_python_step("Check the actual MSIX identity, payload, architecture and tool hashes")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "evidence").mkdir()
            executable = bytearray(128)
            executable[:2] = b"MZ"
            executable[0x3c:0x40] = (64).to_bytes(4, "little")
            executable[64:70] = b"PE\0\0\x64\x86"
            executable = bytes(executable)
            provider = b"provider license\n"
            notice = b"runtime notice\n"
            (root / "provider.txt").write_bytes(provider)
            (root / "runtime.txt").write_bytes(notice)
            manifest = b'<Package xmlns="http://schemas.microsoft.com/appx/manifest/foundation/windows10"><Identity Name="Test.App" Publisher="CN=test" Version="0.5.1.0" ProcessorArchitecture="x64" /></Package>'
            package = root / "test.msix"
            with zipfile.ZipFile(package, "w") as archive:
                for name, data in {
                    "AppxManifest.xml": manifest,
                    "_internal/STORE-MANAGED": b"",
                    "Mediatovideo Converter.exe": executable,
                    "_internal/video_tools/ffmpeg.exe": executable,
                    "_internal/video_tools/ffprobe.exe": executable,
                    "_internal/python314.dll": b"dll bytes",
                    "_internal/_tkinter.pyd": b"pyd bytes",
                    "_internal/build_manifest.json": b"{}",
                    "FFMPEG-LICENSE.txt": provider,
                    "RUNTIME-NOTICES.txt": notice,
                }.items():
                    archive.writestr(name, data)
            env = {**os.environ, "MSIX_OUT": str(package), "IDENTITY_NAME": "Test.App", "PUBLISHER": "CN=test", "APP_VERSION": "0.5.1", "FFMPEG_EXE_SHA256": hashlib.sha256(executable).hexdigest(), "FFPROBE_EXE_SHA256": hashlib.sha256(executable).hexdigest(), "FFMPEG_LICENSE": str(root / "provider.txt"), "WINDOWS_RUNTIME_NOTICES": str(root / "runtime.txt")}
            result = subprocess.run([sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            inventory = json.loads((root / "evidence/windows-payload-inventory.json").read_text())
            entries = {entry["path"]: entry for entry in inventory["files"]}
            self.assertEqual(inventory["package_sha256"], hashlib.sha256(package.read_bytes()).hexdigest())
            self.assertEqual(entries["_internal/python314.dll"]["sha256"], hashlib.sha256(b"dll bytes").hexdigest())
            self.assertIn("_internal/_tkinter.pyd", entries)
            self.assertIn("AppxManifest.xml", entries)
            self.assertIn("_internal/build_manifest.json", entries)
            self.assertIn("RUNTIME-NOTICES.txt", entries)
            (root / "runtime.txt").write_bytes(b"different notice")
            rejected = subprocess.run([sys.executable, "-c", script], cwd=root, env=env, capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("Missing or altered Windows runtime notices", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
