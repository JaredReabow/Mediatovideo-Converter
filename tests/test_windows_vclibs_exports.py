"""Fixture tests for signed SDK framework export evidence."""

from __future__ import annotations

import base64
import ctypes
import hashlib
import io
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "ci"))
import windows_vclibs_exports as probe  # noqa: E402


class VCLibsExportEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.internal = self.root / "private" / "_internal"
        self.internal.mkdir(parents=True)
        self.package = self.root / probe._APPX
        self.package.parent.mkdir(parents=True)
        self.identity = {"name": "Microsoft.VCLibs.140.00.UWPDesktop", "publisher": "CN=Microsoft Corporation",
                         "min_version": "14.0.33728.0"}
        self.sdk = {"status": "available", "identity": self.identity, "sha256": "a" * 64}
        self.imports = {"status": "available", "files": [{"imports": [
            {"dll": "VCRUNTIME140.dll", "delay_load": False, "symbols": ["memcpy", "ordinal:7"]},
            {"dll": "VCRUNTIME140.dll", "delay_load": True, "symbols": ["later"]},
            {"dll": "api-ms-win-crt-runtime-l1-1-0.dll", "delay_load": False, "symbols": ["ignored"]},
        ]}]}
        self.exports = {"memcpy": False, "ordinal:7": False, "later": False}
        self.real_native_trust = probe.windows_vclibs_native_trust
        self.provider_leaf = b"provider-leaf"
        self.packet = len(self.provider_leaf).to_bytes(4, "little") + self.provider_leaf + b"fixture-der"
        native = mock.patch.object(probe, "windows_vclibs_native_trust", return_value=(
            "verified", self.provider_leaf, {"stage": "native-trust-verified", "timestamp": "unknown"}
        ))
        native.start()
        self.addCleanup(native.stop)

    def write_package(self, *, name=None, publisher=None, architecture="x64", version="14.0.33728.0",
                      framework="true", dll=True, duplicate=False, bad_block=False) -> None:
        manifest = ET.Element("Package")
        ET.SubElement(manifest, "Identity", Name=name or self.identity["name"], Publisher=publisher or self.identity["publisher"],
                      ProcessorArchitecture=architecture, Version=version)
        ET.SubElement(ET.SubElement(manifest, "Properties"), "Framework").text = framework
        contents = {"AppxManifest.xml": ET.tostring(manifest)}
        if dll:
            contents["VCRUNTIME140.dll"] = b"synthetic PE bytes"
        blockmap = ET.Element("BlockMap", HashMethod=probe._HASH_METHOD)
        for filename, data in contents.items():
            file_node = ET.SubElement(blockmap, "File", Name=filename, Size=str(len(data)))
            for start in range(0, len(data), 65536):
                block_hash = base64.b64encode(hashlib.sha256(data[start:start + 65536]).digest()).decode()
                ET.SubElement(file_node, "Block", Hash="A" * 44 if bad_block else block_hash)
        contents["AppxBlockMap.xml"] = ET.tostring(blockmap)
        with zipfile.ZipFile(self.package, "w") as z:
            for filename, data in contents.items():
                z.writestr(filename, data)
            z.writestr("AppxSignature.p7x", b"PKCXfixture-der")
            if duplicate:
                z.writestr("vcruntime140.DLL", b"different")

    def run_probe(self, signature="verified") -> dict:
        with mock.patch.object(probe, "windows_framework_manifest", return_value=self.sdk), mock.patch.object(
            probe, "windows_framework_pe_imports", return_value=self.imports
        ), mock.patch.object(probe, "windows_vclibs_exports", return_value=self.exports):
            return probe.windows_vclibs_probe(self.root, self.internal,
                                               signature_check=lambda *args: (signature, {"stage": "fixture"}))

    def test_signed_matching_sdk_and_all_import_types(self) -> None:
        self.write_package()
        result = self.run_probe()
        self.assertEqual(result["status"], "static-export-match")
        self.assertEqual(result["package_sha256"], hashlib.sha256(self.package.read_bytes()).hexdigest())
        self.assertEqual(result["package_identity"]["version"], "14.0.33728.0")
        self.assertEqual(result["dlls"], [{"dll": "vcruntime140.dll", "sha256": hashlib.sha256(b"synthetic PE bytes").hexdigest(),
                                           "imports": 3, "missing": 0, "forwarded": 0}])
        self.assertNotIn(str(self.root), str(result))
        self.assertNotIn("memcpy", str(result))

    def test_untrusted_signature_never_produces_match(self) -> None:
        self.write_package()
        for status in ("signature-untrusted", "signtool-unavailable", "signer-publisher-mismatch", "signer-check-unavailable"):
            with self.subTest(status=status):
                result = self.run_probe(status)
                self.assertEqual((result["status"], result["reason"]), ("unavailable", status))

    def test_mismatched_identity_architecture_version_and_framework_fail(self) -> None:
        for kwargs, reason in (({"name": "Wrong"}, "framework-identity-mismatch"),
                               ({"publisher": "CN=Wrong"}, "framework-identity-mismatch"),
                               ({"architecture": "x86"}, "framework-architecture-mismatch"),
                               ({"version": "14.0.33727.0"}, "framework-version-too-old"),
                               ({"version": "14.bad"}, "invalid-package-version"),
                               ({"framework": "false"}, "framework-identity-invalid")):
            with self.subTest(kwargs=kwargs):
                self.write_package(**kwargs)
                self.assertEqual(self.run_probe()["reason"], reason)

    def test_duplicate_missing_or_tampered_package_member_fails(self) -> None:
        for kwargs, reason in (({"duplicate": True}, "duplicate-package-entry"),
                               ({"dll": False}, "framework-runtime-dll-missing-or-ambiguous"),
                               ({"bad_block": True}, "package-blockmap-hash-mismatch")):
            with self.subTest(kwargs=kwargs):
                self.write_package(**kwargs)
                self.assertEqual(self.run_probe()["reason"], reason)

    def test_missing_or_forwarded_export_never_passes(self) -> None:
        self.write_package()
        del self.exports["later"]
        result = self.run_probe()
        self.assertEqual((result["status"], result["dlls"][0]["missing"]), ("mismatch", 1))
        self.exports["later"] = True
        result = self.run_probe()
        self.assertEqual((result["status"], result["dlls"][0]["forwarded"]), ("mismatch", 1))

    def test_unavailable_sdk_or_imports_fails_closed(self) -> None:
        self.write_package()
        self.sdk["status"] = "unavailable"
        self.assertEqual(self.run_probe()["reason"], "sdk-identity-unavailable")
        self.sdk["status"] = "available"
        self.imports["status"] = "incomplete"
        self.assertEqual(self.run_probe()["reason"], "packaged-imports-unavailable")

    def test_export_parser_distinguishes_names_ordinals_and_forwarders(self) -> None:
        symbols = [types.SimpleNamespace(ordinal=7, name=b"memcpy", forwarder=None),
                   types.SimpleNamespace(ordinal=8, name=b"later", forwarder=b"OTHER.Target")]
        pe = types.SimpleNamespace(FILE_HEADER=types.SimpleNamespace(Machine=0x8664),
                                   DIRECTORY_ENTRY_EXPORT=types.SimpleNamespace(symbols=symbols),
                                   parse_data_directories=lambda **kwargs: None, close=lambda: None)
        fake = types.SimpleNamespace(PE=lambda **kwargs: pe, DIRECTORY_ENTRY={"IMAGE_DIRECTORY_ENTRY_EXPORT": 0})
        with mock.patch.dict(sys.modules, {"pefile": fake}):
            self.assertEqual(probe.windows_vclibs_exports(b"fixture"),
                             {"memcpy": False, "ordinal:7": False, "later": True, "ordinal:8": True})
            pe.FILE_HEADER.Machine = 0x14c
            with self.assertRaisesRegex(probe.WindowsVCLibsEvidenceError, "framework-dll-architecture-mismatch"):
                probe.windows_vclibs_exports(b"fixture")

    def test_actual_signature_wrapper_requires_signtool_and_signer_match(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        with mock.patch.dict(probe.os.environ, {"SystemRoot": str(self.root / "Windows")}), mock.patch.object(
            probe.subprocess, "run", side_effect=[types.SimpleNamespace(returncode=0),
                                                    types.SimpleNamespace(returncode=18, stdout=f"MVSC1|18|{len(self.packet)}".encode())]
        ) as run:
            status, diagnostic = probe.windows_vclibs_signature(self.package, self.root, self.identity["publisher"])
        self.assertEqual(status, "signer-publisher-mismatch")
        self.assertEqual(diagnostic["stage"], "signer-publisher")
        self.assertEqual(diagnostic["powershell_exit_code"], 18)
        self.assertEqual(diagnostic["stdin_bytes_received"], len(self.packet))
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0][1:3], ["verify", "/pa"])
        self.assertTrue(all(call.kwargs["capture_output"] for call in run.call_args_list))
        signer_call = run.call_args_list[1]
        self.assertEqual(signer_call.kwargs["input"], self.packet)
        command = signer_call.args[0][-1]
        self.assertIn("$cms.SignerInfos.Count -ne 1", command)
        self.assertIn("$actual[$i] -ne $packet[4 + $i]", command)
        self.assertIn("$cms.SignerInfos[0].Certificate", command)
        self.assertNotIn("$cms.Certificates", command)
        self.assertNotIn(str(self.root), command)
        with mock.patch.object(probe.subprocess, "run", return_value=types.SimpleNamespace(returncode=1)):
            self.assertEqual(probe.windows_vclibs_signature(self.package, self.root, "publisher")[0], "signature-untrusted")

    def test_signer_rejects_missing_header_duplicate_and_unverified_cms(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        with zipfile.ZipFile(self.package, "a") as archive:
            archive.writestr("APPXSIGNATURE.P7X", b"PKCXother")
        with mock.patch.object(probe.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)) as run:
            self.assertEqual(probe.windows_vclibs_signature(self.package, self.root, "publisher")[0], "signer-structure-invalid")
            self.assertEqual(run.call_count, 1)
        with zipfile.ZipFile(self.package, "w") as archive:
            archive.writestr("AppxSignature.p7x", b"WRONG-header")
        with mock.patch.object(probe.subprocess, "run", return_value=types.SimpleNamespace(returncode=0)):
            self.assertEqual(probe.windows_vclibs_signature(self.package, self.root, "publisher")[0], "signer-structure-invalid")
        self.write_package()
        with mock.patch.dict(probe.os.environ, {"SystemRoot": str(self.root / "Windows")}), mock.patch.object(
            probe.subprocess, "run", side_effect=[types.SimpleNamespace(returncode=0),
                                                    types.SimpleNamespace(returncode=16, stdout=f"MVSC1|16|{len(self.packet)}".encode())]
        ):
            status, diagnostic = probe.windows_vclibs_signature(self.package, self.root, "publisher")
            self.assertEqual(status, "signer-provider-mismatch")
            self.assertEqual(diagnostic["stage"], "native-signer-mismatch")

    def test_signer_rejects_missing_or_multiple_signers(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        with mock.patch.dict(probe.os.environ, {"SystemRoot": str(self.root / "Windows")}), mock.patch.object(
            probe.subprocess, "run", side_effect=[types.SimpleNamespace(returncode=0),
                                                    types.SimpleNamespace(returncode=15, stdout=f"MVSC1|15|{len(self.packet)}".encode())]
        ):
            self.assertEqual(probe.windows_vclibs_signature(self.package, self.root, "publisher")[0], "signer-structure-invalid")

    def test_signer_reports_each_fixed_stage_and_only_safe_counts(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        stages = {
            0: (len(self.packet), "verified", "verified"),
            11: (-1, "signer-check-unavailable", "assembly-load"),
            12: (-1, "signer-check-unavailable", "stdin-read"),
            13: (0, "signer-check-unavailable", "stdin-length-mismatch"),
            14: (len(self.packet), "signer-check-unavailable", "cms-decode"),
            15: (len(self.packet), "signer-structure-invalid", "signer-count"),
            16: (len(self.packet), "signer-provider-mismatch", "native-signer-mismatch"),
            17: (len(self.packet), "signer-structure-invalid", "signer-certificate"),
            18: (len(self.packet), "signer-publisher-mismatch", "signer-publisher"),
            19: (len(self.packet), "signer-check-unavailable", "input-packet-invalid"),
        }
        for code, (received, expected_status, expected_stage) in stages.items():
            with self.subTest(stage=expected_stage), mock.patch.dict(
                probe.os.environ, {"SystemRoot": str(self.root / "Windows")}
            ), mock.patch.object(probe.subprocess, "run", side_effect=[
                types.SimpleNamespace(returncode=0),
                types.SimpleNamespace(returncode=code, stdout=f"MVSC1|{code}|{received}".encode()),
            ]):
                status, diagnostic = probe.windows_vclibs_signature(self.package, self.root, "publisher")
                self.assertEqual(status, expected_status)
                self.assertEqual(diagnostic["stage"], expected_stage)
                self.assertEqual(diagnostic["signtool_exit_code"], 0)
                self.assertEqual(diagnostic["powershell_exit_code"], code)
                self.assertEqual(diagnostic["stdin_bytes_expected"], len(self.packet))
                self.assertEqual(diagnostic["stdin_bytes_received"], None if received < 0 else received)
                self.assertNotIn(str(self.root), str(diagnostic))

    def test_missing_or_forged_diagnostic_cannot_claim_verification(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        for code, stdout, expected_stage in ((1, b"private path and exception", "powershell-no-diagnostic"),
                                              (0, b"MVSC1|0|0", "powershell-invalid-diagnostic"),
                                              (0, f"MVSC1|16|{len(self.packet)}".encode(), "powershell-invalid-diagnostic")):
            with self.subTest(stage=expected_stage), mock.patch.dict(
                probe.os.environ, {"SystemRoot": str(self.root / "Windows")}
            ), mock.patch.object(probe.subprocess, "run", side_effect=[
                types.SimpleNamespace(returncode=0), types.SimpleNamespace(returncode=code, stdout=stdout),
            ]):
                status, diagnostic = probe.windows_vclibs_signature(self.package, self.root, "publisher")
                self.assertEqual(status, "signer-check-unavailable")
                self.assertEqual(diagnostic["stage"], expected_stage)
                self.assertNotIn("private", str(diagnostic))

    def test_powershell_startup_error_is_reported_without_exception_text(self) -> None:
        sdk_tool = self.root / "Windows Kits/10/bin/10.0.26100.0/x64/signtool.exe"
        sdk_tool.parent.mkdir(parents=True)
        sdk_tool.write_bytes(b"fixture")
        self.write_package()
        with mock.patch.dict(probe.os.environ, {"SystemRoot": str(self.root / "Windows")}), mock.patch.object(
            probe.subprocess, "run", side_effect=[types.SimpleNamespace(returncode=0), OSError("private path")]
        ):
            status, diagnostic = probe.windows_vclibs_signature(self.package, self.root, "publisher")
        self.assertEqual(status, "signature-check-unavailable")
        self.assertEqual(diagnostic["stage"], "powershell-startup")
        self.assertEqual(diagnostic["signtool_exit_code"], 0)
        self.assertNotIn("private", str(diagnostic))

    def test_native_trust_closes_state_on_success_rejection_and_failure(self) -> None:
        for mode in ("success", "rejected", "verify-error", "leaf-error", "close-error"):
            with self.subTest(mode=mode):
                events = []
                class FakeVerifier:
                    def verify(self):
                        events.append("verify")
                        if mode == "verify-error":
                            raise OSError("private error")
                        return 0 if mode != "rejected" else -1
                    def signer_der(self):
                        events.append("signer")
                        if mode == "leaf-error":
                            raise ValueError("private error")
                        return b"provider-leaf"
                    def close(self):
                        events.append("close")
                        if mode == "close-error":
                            raise OSError("private error")
                        return 0
                status, leaf, diag = self.real_native_trust(self.package, factory=lambda path: FakeVerifier())
                self.assertEqual(events[-1], "close")
                self.assertEqual(diag["timestamp"], "unknown")
                self.assertNotIn("private", str(diag))
                if mode == "success":
                    self.assertEqual((status, leaf, events), ("verified", b"provider-leaf", ["verify", "signer", "close"]))
                    self.assertEqual(diag["close_code"], 0)
                else:
                    self.assertIsNone(leaf)
                    self.assertNotEqual(status, "verified")
                    if mode == "rejected":
                        self.assertEqual(events, ["verify", "close"])
                        self.assertEqual(status, "native-trust-rejected")

    def test_native_trust_missing_api_fails_closed(self) -> None:
        def missing_api(path):
            raise AttributeError("private detail")
        status, leaf, diag = self.real_native_trust(self.package, factory=missing_api)
        self.assertEqual((status, leaf, diag["stage"]), ("native-trust-unavailable", None, "native-trust-startup"))
        self.assertNotIn("private", str(diag))

    def test_provider_leaf_is_copied_before_state_close(self) -> None:
        data = ctypes.create_string_buffer(b"provider-leaf")
        context = probe._CertContextPrefix(1, ctypes.addressof(data), len(b"provider-leaf"))
        certificate = probe._ProviderCertPrefix(ctypes.sizeof(probe._ProviderCertPrefix), ctypes.addressof(context))
        verifier = object.__new__(probe._WindowsTrustVerifier)
        verifier.data = probe._WintrustData()
        verifier.data.state = 123
        verifier.api = types.SimpleNamespace(
            WTHelperProvDataFromStateData=lambda state: 1,
            WTHelperGetProvSignerFromChain=lambda provider, index, counter, counter_index: 2 if index == 0 else 0,
            WTHelperGetProvCertFromChain=lambda signer, index: ctypes.addressof(certificate),
        )
        self.assertEqual(verifier.signer_der(), b"provider-leaf")
        verifier.api.WTHelperGetProvSignerFromChain = lambda *args: 2
        with self.assertRaisesRegex(probe.WindowsVCLibsEvidenceError, "ambiguous"):
            verifier.signer_der()

    def test_multiblock_member_is_checked_in_64k_chunks(self) -> None:
        data = b"a" * 65536 + b"tail"
        blockmap = ET.Element("BlockMap", HashMethod=probe._HASH_METHOD)
        item = ET.SubElement(blockmap, "File", Name="runtime.dll", Size=str(len(data)))
        for chunk in (data[:65536], data[65536:]):
            ET.SubElement(item, "Block", Hash=base64.b64encode(hashlib.sha256(chunk).digest()).decode())
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("runtime.dll", data)
            archive.writestr("AppxBlockMap.xml", ET.tostring(blockmap))
        with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
            members = probe.windows_vclibs_members(archive)
            blocks = probe.windows_vclibs_blockmap(archive, members)
            self.assertEqual(probe.windows_vclibs_verified_member(archive, members, blocks, "runtime.dll"), data)


if __name__ == "__main__":
    unittest.main()
