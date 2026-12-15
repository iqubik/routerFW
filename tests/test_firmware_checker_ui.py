"""Shared checker UI: safe selection, paging and strictly read-only dispatch."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import firmware_checker as checker


class FirmwareCheckerUITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.collection = self.root / "firmware_output" / "imagebuilder" / "demo" / "my-build"
        self.collection.mkdir(parents=True)
        self.image = self.collection / ("openwrt-" + "chip-" * 12 + "squashfs-factory.img")
        self.image.write_bytes(b"fixture")
        (self.collection / checker.validate.SNAPSHOT).write_text(
            json.dumps({"profile_id": "demo", "target_profile": "vendor_board"}), encoding="utf-8")
        (self.collection / "profiles.json").write_text(json.dumps({
            "profiles": {"vendor_board": {"images": [{"name": self.image.name}]}}}), encoding="utf-8")

    def operate(self, answers, lang="EN"):
        output = StringIO()
        with (checker.using_locale(lang), redirect_stdout(output),
              patch("builtins.input", side_effect=answers)):
            self.assertEqual(checker.operate(self.root), 0)
        return output.getvalue()

    def test_quick_uses_snapshot_profile_and_is_offline(self):
        rows = [("SHA256 manifest", True, "match"), ("current profile", False, "changed"),
                ("current profile packages", None, "libnetfilter-queue")]
        with patch.object(checker.validate, "verify", return_value=rows) as verify, \
                patch.object(checker, "docker_for") as docker:
            output = self.operate(["1", "", "", "0"])
        verify.assert_called_once_with(self.collection, "demo", strict_profile=True, metadata_only=True)
        docker.assert_not_called()
        self.assertIn("[OK]", output)
        self.assertIn("[FAIL]", output)
        self.assertIn("[UNVERIFIED]", output)
        self.assertIn("libnetfilter-queue", output)
        self.assertIn("Passed: 1 | Failed: 1 | Unverified: 1", output)

    def test_quick_ambiguous_manifest_prompts_image_selection(self):
        with patch.object(checker.validate, "verify", return_value=[
                ("package manifest", None, "one.manifest, two.manifest")]):
            output = self.operate(["1", "", "", "0"])
        self.assertIn("[UNVERIFIED]", output)
        self.assertIn("choose a specific image", output)
        self.assertIn("Failed: 0 | Unverified: 1", output)
        self.assertNotIn("[FAIL]", output)

    def test_full_uses_exact_image_with_all_checks_and_strict_profile(self):
        with patch.object(checker.audit, "run", return_value=1) as run, \
                patch.object(checker, "docker_for", return_value="docker.exe"):
            self.operate(["2", "1", "1", "", "0"])
        run.assert_called_once_with(self.collection, self.image, "demo", checker.audit.CHECKS,
                                    self.root / "artifacts/firmware_audit", strict_profile=True,
                                    docker_cli="docker.exe")

    def test_cancel_does_not_call_docker_and_all_languages_render(self):
        with patch.object(checker, "docker_for") as docker:
            for language in ("RU", "EN", "FA", "ZH"):
                output = self.operate(["2", "1", "0", "0"], language)
                self.assertIn("[0]", output)
        docker.assert_not_called()

    def test_picker_handles_pagination_and_keeps_image_variant_visible(self):
        output = StringIO()
        with (checker.using_locale("EN"), redirect_stdout(output),
              patch.object(checker, "viewport", return_value=(65, 2)),
              patch("builtins.input", side_effect=["n", "4"])):
            self.assertEqual(checker.choose("Pick", list("abcde"), label=str, color=False), "d")
        self.assertIn("Page 2/3", output.getvalue())
        self.assertIn("squashfs-factory.img", checker.fit(self.image.name, 62, keep_suffix=True))

    def test_history_does_not_pass_empty_or_inconsistent_report(self):
        path = self.root / "report.json"
        with checker.using_locale("EN"):
            for report in (
                {"schema": 1, "status": "pass", "results": []},
                {"schema": 1, "status": "mystery", "results": [{"check": "a", "status": "pass", "ok": True}]},
                {"schema": 1, "status": "pass", "results": [{"check": "a", "status": "fail", "ok": True}]},
                {"schema": 1, "status": "pass", "results": [{"check": "a", "status": "unverified", "ok": False}]},
            ):
                path.write_text(json.dumps(report), encoding="utf-8")
                with self.assertRaises(ValueError):
                    checker.read_report(path)
        good = {"schema": 1, "status": "partial",
                "results": [{"check": "a", "status": "unverified", "ok": False}]}
        path.write_text(json.dumps(good), encoding="utf-8")
        self.assertEqual(checker.read_report(path), good)

    def test_farsi_joiner_is_preserved_but_terminal_control_is_removed(self):
        self.assertEqual(checker.safe_text("می\u200cشوند\x1b"), "می\u200cشوند?")

    def test_filters_bootloader_and_untrusted_report_paths(self):
        loader = self.collection / "openwrt-u-boot.bin"
        loader.write_bytes(b"not rootfs")
        meta = self.collection / "profiles.json"
        payload = json.loads(meta.read_text())
        payload["profiles"]["vendor_board"]["images"].append({"name": loader.name})
        meta.write_text(json.dumps(payload), encoding="utf-8")
        self.assertEqual(checker.images_for(self.collection, "vendor_board"), [self.image])
        artifacts = self.root / "artifacts"
        artifacts.write_bytes(b"not directory")
        with self.assertRaises(ValueError), checker.using_locale("EN"):
            checker.report_items(self.root)


if __name__ == "__main__":
    unittest.main()
