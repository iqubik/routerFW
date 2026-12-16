"""Contract tests for the standalone rescue/persistent image separation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "firmware_audit"))
sys.path.insert(0, str(ROOT / "scripts"))
import run_audit as audit
import validate_build


class RescueAuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.image = self.root / "sample-initramfs-factory.img"
        self.image.write_bytes(b"fixture")
        self.persistent = self.root / "sample-squashfs-sysupgrade.bin"
        self.persistent.write_bytes(b"persistent")
        self.metadata = {"profiles": {"device": {"image_prefix": "sample", "images": [
            {"name": self.image.name, "sha256": audit.sha256(self.image), "type": "initramfs-factory.img"},
            {"name": self.persistent.name, "sha256": audit.sha256(self.persistent), "type": "sysupgrade"},
        ]}}}
        self.snapshot = {"target_profile": "device", "profile_id": "p"}
        (self.root / "profiles.json").write_text(json.dumps(self.metadata))
        (self.root / "routerfw-build-snapshot.json").write_text(json.dumps(self.snapshot))
        self.generic = self.root / "sample.manifest"
        self.generic.write_text("test - 1\n")

    def test_exact_identity_required_for_rescue(self):
        selected = audit.audit_selected_image(self.image, self.metadata, self.snapshot, "p", self.root)
        self.assertEqual(audit.audit_image_kind(self.image, self.metadata, selected), "rescue-initramfs")
        self.assertEqual(audit.audit_image_kind(self.image, self.metadata, {"status": "fail"}), "persistent")
        self.metadata["profiles"]["another"] = self.metadata["profiles"]["device"]
        self.assertEqual(audit.audit_image_kind(self.image, self.metadata, selected), "persistent")

    def test_manifest_selection_no_cross_variant_or_ambiguous_evidence(self):
        select = audit.select_package_manifest
        self.assertIsNone(select(self.root, self.image, "rescue-initramfs", metadata=self.metadata))
        self.assertEqual(select(self.root, self.persistent, "persistent", metadata=self.metadata), self.generic)
        image_exact = self.root / (self.image.name + ".manifest")
        image_exact.touch()
        self.assertEqual(select(self.root, self.image, "rescue-initramfs", metadata=self.metadata), image_exact)
        (self.root / (self.image.stem + ".manifest")).touch()
        self.assertIsNone(select(self.root, self.image, "rescue-initramfs", metadata=self.metadata))
        self.generic.unlink()
        self.assertIsNone(select(self.root, self.persistent, "persistent", metadata=self.metadata))

    def test_tree_only_preserves_strict_rescue_manifest_verdict(self):
        manifest = self.root / (self.image.name + ".manifest")
        report = self.root / "audit.json"
        argv = ["run_audit", "--artifact-dir", str(self.root), "--repo", str(self.root),
                "--profile-id", "p", "--image", str(self.image), "--checks", "tree",
                "--report", str(report), "--tree-report", str(self.root / "tree.json")]
        real_tmp = tempfile.TemporaryDirectory
        with (patch.object(sys, "argv", argv), patch.object(sys, "path", sys.path.copy()),
              patch.object(audit.tempfile, "TemporaryDirectory", side_effect=lambda **_: real_tmp()),
              patch.object(audit, "extract", return_value=self.root)):
            for contents, status in ((None, "unverified"), ("test - 1\n", "pass"),
                                     ("test\n", "fail"), ("test - 1\ntest - 1\n", "fail")):
                with self.subTest(contents=contents):
                    if contents is not None:
                        manifest.write_text(contents, encoding="utf-8")
                    self.assertEqual(audit.main(), 1)
                    rows = json.loads(report.read_text(encoding="utf-8"))["results"]
                    self.assertEqual([r["status"] for r in rows if r["check"] == "package manifest"], [status])
                    self.assertEqual([r["status"] for r in rows if r["check"] == "current profile packages"],
                                     ["not_applicable"])

    def test_runner_separates_rescue_and_persistent_checks(self):
        normal_verify = [("package manifest", True, "exists"),
                         ("current profile packages", False, "drift"), ("snapshot profile", True, "ok")]
        ok = {"check": "custom files", "status": "pass", "ok": True, "detail": "ok"}
        real_tmp = tempfile.TemporaryDirectory
        with (patch.object(audit.tempfile, "TemporaryDirectory", side_effect=lambda **_: real_tmp()),
              patch.object(audit, "extract", return_value=self.root),
              patch.object(audit, "audit_rootfs_identity", return_value={"check": "rootfs", "status": "pass",
                                                                       "ok": True, "detail": "ok"}),
              patch.object(audit, "check_custom_files", return_value=ok) as overlay,
              patch.object(audit, "check_packages", return_value={**ok, "check": "installed packages"}) as packages,
              patch.object(audit, "installed_packages", return_value=({"test": "1"}, "opkg")),
              patch.object(audit, "installed_providers", return_value={"alias": {"test"}}) as providers,
              patch.object(validate_build, "verify", return_value=normal_verify) as verify):
            report = self.root / "report.json"
            args = ["--artifact-dir", str(self.root), "--repo", str(self.root), "--profile-id", "p",
                    "--checks", "packages", "custom-files", "--report", str(report), "--tree-report", str(report)]
            with patch.object(sys, "argv", ["run_audit"] + args + ["--image", str(self.image)]):
                self.assertEqual(audit.main(), 1)
            evidence = json.loads(report.read_text())
            self.assertEqual(evidence["status"], "partial")
            self.assertEqual(evidence["installed_software"], [{"name": "test", "version": "1"}])
            self.assertIsNone(evidence["package_manifest"])
            overlay.assert_not_called()
            packages.assert_not_called()
            providers.assert_not_called()
            with patch.object(sys, "argv", ["run_audit"] + args + ["--image", str(self.persistent)]):
                self.assertEqual(audit.main(), 1)
            overlay.assert_called_once()
            providers.assert_called_once_with(self.root, self.generic)
            packages.assert_called_once_with(self.root, self.generic)
            self.assertEqual(verify.call_args.kwargs["package_manifest"], self.generic)
            self.assertEqual(json.loads(report.read_text())["status"], "fail")


if __name__ == "__main__":
    unittest.main()
