"""Regression tests for opkg virtual-package evidence and exact manifest selection."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/firmware_audit"))
import validate_build
from check_packages import installed_providers


class FirmwarePackageProviderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "collection"
        self.out.mkdir()
        (self.root / "profiles").mkdir()
        self.profile = self.root / "profiles/demo.conf"
        self.profile.write_text('IMAGE_PKGS="libnetfilter-queue"\n', encoding="utf-8")
        self.status = self.root / "rootfs/usr/lib/opkg/status"
        self.status.parent.mkdir(parents=True)
        self.record = ("Package: libnetfilter-queue1\nVersion: 1.0.5-r4\n"
                       "Status: install ok installed\nProvides: libnetfilter-queue\n")
        self.status.write_text(self.record, encoding="utf-8")
        self.manifest = self.out / "demo.manifest"
        self.manifest.write_text("libnetfilter-queue1 - 1.0.5-r4\n", encoding="utf-8")

    def proof(self):
        return installed_providers(self.root / "rootfs", self.manifest)

    def verify(self, proof=None, **options):
        with patch.object(validate_build, "ROOT", self.root):
            return {name: (ok, detail) for name, ok, detail in
                    validate_build.verify(self.out, "demo", True, provided_packages=proof, **options)}

    def test_affected_ib_profiles_keep_the_curl_ca_dependency(self):
        for name in ("giga_24105_main_full", "giga_24105_rep_full", "rax3000m_i_24104_full"):
            with self.subTest(profile=name):
                f = ROOT / "profiles" / f"{name}.conf"
                ib, ib_excluded = validate_build.profile_packages(
                    validate_build.profile_values(f, package_mode="imagebuilder"), "imagebuilder")
                sb, sb_excluded = validate_build.profile_packages(
                    validate_build.profile_values(f, package_mode="sourcebuilder"), "sourcebuilder")
                self.assertTrue({"ca-bundle", "ca-certificates"} <= ib)
                self.assertNotIn("ca-bundle", ib_excluded)
                self.assertIn("ca-certificates", sb)
                self.assertIn("ca-bundle", sb_excluded)
                if name.startswith("giga_"):
                    self.assertIn("libopenssl-legacy", ib)
                    self.assertIn("CONFIG_PACKAGE_libopenssl-legacy=y",
                                  f.read_text(encoding="utf-8-sig"))

    def test_virtual_requires_rootfs_proof_not_name_similarity(self):
        self.assertFalse(self.verify()["current profile packages"][0])
        self.assertEqual(self.proof(), {"libnetfilter-queue": {"libnetfilter-queue1"}})
        check = self.verify(self.proof())["current profile packages"]
        self.assertTrue(check[0])
        self.assertIn("confirmed Provides", check[1])

    def test_excluded_package_does_not_get_a_waiver(self):
        self.profile.write_text('IMAGE_PKGS="libnetfilter-queue -libnetfilter-queue1"\n', encoding="utf-8")
        ok, detail = self.verify(self.proof())["current profile packages"]
        self.assertFalse(ok)
        self.assertIn("excluded-but-present=['libnetfilter-queue1']", detail)

    def test_metadata_only_distinguishes_unverified_provides_from_exclusion(self):
        checks = self.verify(metadata_only=True)
        self.assertEqual(checks["current profile packages"], (None, "libnetfilter-queue"))
        self.profile.write_text('IMAGE_PKGS="libnetfilter-queue -libnetfilter-queue1"\n', encoding="utf-8")
        with patch.object(validate_build, "ROOT", self.root):
            rows = validate_build.verify(self.out, "demo", True, metadata_only=True)
        package_rows = [(ok, detail) for name, ok, detail in rows if name == "current profile packages"]
        self.assertEqual(package_rows, [
            (False, "input drift: excluded-but-present=['libnetfilter-queue1']"),
            (None, "libnetfilter-queue"),
        ])
        self.assertFalse(self.verify()["current profile packages"][0])

    def test_conflicts_and_wrong_version_cannot_supply_proof(self):
        for text in (self.record * 2, self.record + "\n" + self.record.replace("1.0.5-r4", "other"),
                     self.record.replace("install ok installed", "deinstall ok config-files"),
                     self.record.replace("1.0.5-r4", "1.0.5-r3"),
                     self.record + "Provides: forged\n"):
            with self.subTest(text=text):
                self.status.write_text(text.replace("Provides: libnetfilter-queue\nPackage:",
                                                    "Provides: libnetfilter-queue\n\nPackage:"), encoding="utf-8")
                self.assertEqual(self.proof(), {})
        self.status.write_text(self.record, encoding="utf-8")
        self.manifest.write_text("libnetfilter-queue1 - 1.0.5-r4\nanother-package - 1\n", encoding="utf-8")
        self.assertEqual(self.proof(), {})

    def test_exact_resolver_rejection_never_falls_back_to_the_only_wrong_manifest(self):
        checks = self.verify(manifest_resolved=True)
        self.assertFalse(checks["package manifest"][0])

    def test_metadata_only_distinguishes_ambiguous_manifests_from_invalid_ones(self):
        second = self.out / "another.manifest"
        second.write_text("test - 1\n", encoding="utf-8")
        checks = self.verify(metadata_only=True)
        self.assertEqual(checks["package manifest"], (None, "another.manifest, demo.manifest"))
        self.assertNotIn("current profile packages", checks)
        self.assertFalse(self.verify()["package manifest"][0])
        second.write_text("", encoding="utf-8")
        self.assertFalse(self.verify(metadata_only=True)["package manifest"][0])
        second.unlink()
        self.manifest.write_text("invalid package record\n", encoding="utf-8")
        self.assertFalse(self.verify(metadata_only=True)["package manifest"][0])
        self.manifest.unlink()
        self.assertFalse(self.verify(metadata_only=True)["package manifest"][0])

    def test_multiple_manifests_are_not_resolved_by_filename_order(self):
        (self.out / "000-rescue.manifest").write_text("wrong - 1\n", encoding="utf-8")
        self.assertFalse(self.verify()["package manifest"][0])
        checks = self.verify(self.proof(), package_manifest=self.manifest)
        self.assertTrue(checks["package manifest"][0])
        self.assertTrue(checks["current profile packages"][0])


if __name__ == "__main__":
    unittest.main()
