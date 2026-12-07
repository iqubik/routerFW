"""Public audit runner localization; no firmware or Docker needed."""
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
from string import Formatter
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import acceptance
import audit_firmware
import build_and_audit
import validate_build
from system.lang.operator import text, using_locale


class AuditCliLocaleTests(unittest.TestCase):
    def test_all_help_pages_use_the_requested_catalog(self):
        for module, key in ((acceptance, "accept_desc"), (audit_firmware, "audit_desc"),
                            (build_and_audit, "build_desc"), (validate_build, "validate_desc")):
            for loc in ("EN", "RU", "FA", "ZH"):
                argv = [str(module.__file__), "--lang", loc, "--help"]
                with self.subTest(module=module.__name__, locale=loc), redirect_stdout(io.StringIO()) as out, \
                        patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as result:
                    module.main()
                self.assertEqual(result.exception.code, 0)
                with using_locale(loc):
                    self.assertIn(text(key, domain="audit"), " ".join(out.getvalue().split()))

    def test_all_audit_catalogs_preserve_template_parameters(self):
        catalogs = {}
        for loc in ("en", "ru", "fa", "zh"):
            entries = {}
            for line in (ROOT / f"system/lang/audit.{loc}.env").read_text(encoding="utf-8").splitlines():
                if not line or line.startswith("#"):
                    continue
                key, value = line.split("=", 1)
                self.assertNotIn(key, entries)
                self.assertTrue(value.strip())
                entries[key] = sorted(field for _, field, _, _ in Formatter().parse(value)
                                      if field is not None)
            catalogs[loc] = entries
        for loc in ("ru", "fa", "zh"):
            self.assertEqual(catalogs[loc], catalogs["en"], loc)

    def test_enter_cancels_acceptance_build_with_localized_explanation(self):
        with patch.object(acceptance, "load_scenarios",
                          return_value={"scenarios": [{"id": "R01", "profile": "sample"}]}), \
                using_locale("FA"), patch("builtins.input", side_effect=["7", "", ""]), \
                redirect_stdout(io.StringIO()) as out:
            self.assertIsNone(acceptance.interactive_args())
            self.assertIn(text("accept_confirm_run", domain="audit", scenario="R01"), out.getvalue())

    def test_preflight_enter_is_offline_in_every_locale(self):
        for loc in ("EN", "RU", "FA", "ZH"):
            with using_locale(loc), patch("builtins.input", side_effect=["4", "", ""]), \
                    patch.object(acceptance, "load_scenarios",
                                 return_value={"scenarios": [{"id": "R01", "profile": "sample"}]}), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(acceptance.interactive_args(), ["preflight", "R01", "--offline"])

    def test_generated_compose_mounts_runtime_catalogs_readonly_in_both_modes(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        for mode in ("sourcebuilder", "imagebuilder"):
            scenario = next(s for s in acceptance.load_scenarios()["scenarios"] if s["builder"] == mode)
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(dir=ROOT / "tmp") as work:
                work = Path(work)
                stage = acceptance.stage_scenario(scenario, work)
                compose, _ = acceptance.compose_file(scenario, stage, work)
                self.assertIn('target: "/routerfw-lang"\n        read_only: true',
                              compose.read_text(encoding="utf-8"))

    def test_acceptance_recognizes_locale_independent_builder_evidence(self):
        lock = {"url": "https://example.invalid/builder.tar.zst", "sha256": "a" * 64}
        scenario = {"builder": "imagebuilder", "imagebuilder_lock": lock}
        snapshot = {"imagebuilder": {"url": lock["url"], "archive_sha256": lock["sha256"]}}
        marker = "[ROUTERFW_EVIDENCE] IMAGEBUILDER_SHA256_VERIFIED"
        for language in ("EN", "RU", "FA", "ZH"):
            with using_locale(language):
                log = text("audit_report_title", domain="audit") + "\n" + marker + "\n"
            self.assertTrue(acceptance.prior_build_source_is_bound(scenario, log, snapshot))
            self.assertFalse(acceptance.prior_build_source_is_bound(scenario, log, {}))
        compose_line = "\x1b[34mbuilder-openwrt-1  | \x1b[0m" + marker + "\n"
        self.assertTrue(acceptance.prior_build_source_is_bound(scenario, compose_line, snapshot))
        self.assertFalse(acceptance.prior_build_source_is_bound(scenario, "echo " + marker, snapshot))

    def test_non_interactive_error_explains_how_to_continue_in_chinese(self):
        with redirect_stderr(io.StringIO()) as out, self.assertRaises(SystemExit) as result:
            audit_firmware.main(["--lang", "ZH", "--non-interactive"])
        self.assertEqual(result.exception.code, 2)
        self.assertIn("必须指定集合或镜像路径", out.getvalue())
