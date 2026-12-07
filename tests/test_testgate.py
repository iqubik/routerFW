"""Small checks for testgate's summary and output classification."""

from __future__ import annotations

import importlib.util
import io
import os
import shutil
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import temp_support

MODULE_PATH = Path(__file__).resolve().parents[1] / "testgate.py"
SPEC = importlib.util.spec_from_file_location("routerfw_testgate", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
testgate = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(MODULE_PATH.parent), *sys.path]):
    SPEC.loader.exec_module(testgate)


class TestgateTests(unittest.TestCase):
    def test_summary_parser_accepts_both_suite_labels_and_ansi(self):
        self.assertEqual(testgate.parse_summary(["== Итого: 56 OK, 2 FAIL === "]), (56, 2))
        self.assertEqual(testgate.parse_summary(["=== Итого: 57 OK, 0 FAIL ==="]), (57, 0))
        self.assertEqual(testgate.parse_summary(["\x1b[32m=== Total: 50 OK, 2 FAIL ===\x1b[0m"]), (50, 2))

    def test_malformed_or_ambiguous_machine_record_cannot_fallback(self):
        valid = "[ROUTERFW_TEST_SUMMARY v1] pass=57 fail=0"
        legacy = "=== Итого: 57 OK, 0 FAIL ==="
        for bad in (
            "[ROUTERFW_TEST_SUMMARY v2] pass=57 fail=0",
            "[ROUTERFW_TEST_SUMMARY v1] pass=-1 fail=0",
            "[ROUTERFW_TEST_SUMMARY v1] pass=57 fail=0 extra",
            "[ROUTERFW_TEST_SUMMARY v1] pass=五 fail=0",
            valid + " trailing",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(testgate.parse_summary([legacy, bad]))
        self.assertIsNone(testgate.parse_summary([valid, valid]))
        self.assertIsNone(testgate.parse_summary(["missing"]))
        self.assertEqual(testgate.parse_summary([legacy, valid]), (57, 0))
        self.assertEqual(testgate.parse_summary([valid, "=== Total: 50 OK, 2 FAIL ==="]), (57, 0))

    def test_report_and_suite_status_in_all_locales(self):
        labels = {"RU": "Результат", "EN": "Result", "FA": "نتیجه", "ZH": "结果"}
        for lang, label in labels.items():
            for code, counts, expected in ((0, (1, 0), True), (1, (1, 0), False), (0, (1, 1), False),
                                           (0, (0, 0), False), (0, None, False)):
                with self.subTest(lang=lang, code=code, counts=counts), tempfile.TemporaryDirectory() as work:
                    root = Path(work)
                    with testgate.using_locale(lang):
                        self.assertEqual(testgate.save_summary(
                            root, {"bat": (code, counts), "wsl": (0, (1, 0))},
                            {"bat": 1.0, "wsl": 2.0}, 2.0, None, [],), expected)
                        report = (root / "summary.md").read_text(encoding="utf-8")
                        self.assertIn(label, report)
                        self.assertIn("**" + testgate.result_label(expected) + "**", report)

    def test_native_harness_has_independent_summary_in_all_locales(self):
        if os.name == "nt":
            command = 'cmd.exe /d /c tester.bat "BOM Signature"'
        elif shutil.which("bash"):
            command = ["bash", "./tester.sh", "Shell Syntax"]
        else:
            self.skipTest("Native Bash not available")
        with tempfile.TemporaryDirectory() as work:
            for lang in ("RU", "EN", "FA", "ZH"):
                path = Path(work) / (lang + ".log")
                with self.subTest(lang=lang):
                    result = subprocess.run(
                        command, cwd=MODULE_PATH.parent, check=False, capture_output=True,
                        text=True, encoding="utf-8", errors="replace", timeout=30,
                        env={**os.environ, "SYS_LANG": lang, "ROUTERFW_TEST_LOG": str(path)},
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    lines = [line.rstrip() for line in result.stdout.splitlines()]
                    with testgate.using_locale(lang):
                        self.assertIn("=== " + testgate.text("gate_counts", passed=1, failed=0) + " ===",
                                      lines)
                    self.assertIn("[ROUTERFW_TEST_SUMMARY v1] pass=1 fail=0", lines)
                    self.assertEqual(testgate.parse_summary(result.stdout.splitlines()), (1, 0))
                    self.assertEqual(testgate.parse_summary(
                        path.read_text(encoding="utf-8").splitlines()), (1, 0))

    def test_line_status_overrides_suite_color(self):
        self.assertEqual(testgate.line_color("[OK] Shell Syntax"), testgate.COLORS["ok"])
        self.assertEqual(testgate.line_color("[FAIL] Docker Smoke"), testgate.COLORS["fail"])
        self.assertIsNone(testgate.line_color("--- Check: Docker Smoke ---"))

    def test_duration_keeps_milliseconds_and_rolls_over(self):
        self.assertEqual(testgate.format_duration(3661.4), "01:01:01.400")
        self.assertEqual(testgate.format_duration(59.9996), "00:01:00.000")

    def test_suite_exit_records_its_own_elapsed_time(self):
        finished = {}
        with patch.object(testgate.time, "perf_counter", side_effect=[13.5, 21.0]):
            testgate.wait_suite("wsl", Mock(wait=lambda: 0), 10.0, finished)
            testgate.wait_suite("bat", Mock(wait=lambda: 1), 11.0, finished)
        self.assertEqual(finished, {"wsl": (0, 3.5), "bat": (1, 10.0)})

    def test_slowest_checks_are_ranked_across_suites(self):
        timings = [(ms, "bat", "a") for ms in range(1, 7)]
        timings.append((1100, "wsl", "check with spaces"))
        top = testgate.slowest_tests(timings)
        self.assertEqual(len(top), 5)
        self.assertEqual(top[0], "1.100 s | WSL | check with spaces")
        self.assertEqual(top[-1], "0.003 s | BAT | a")

    def test_parallel_suite_limit_is_shared_with_bat_and_wsl(self):
        cases = [
            ([], {}, [], "4", "Debian", "RU"),
            ([], {"ROUTERFW_TEST_JOBS": "6", "SYS_LANG": "FA"}, [], "6", "Debian", "FA"),
            (["--jobs", "2", "--lang=ZH"], {"ROUTERFW_TEST_JOBS": "6"}, [], "2", "Debian", "ZH"),
            (["--menu"], {}, ["Ubuntu", "3", "y"], "3", "Ubuntu", "RU"),
        ]
        for args, env, answers, jobs, distro, locale in cases:
            with self.subTest(args=args, env=env), tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                def fake_suite(command, env):
                    return Mock(stdout=iter(["=== Total: 1 OK, 0 FAIL ===\n"]), wait=lambda: 0)

                with patch.object(testgate, "ROOT", root), \
                        patch.object(testgate, "WSL_DISTRO", "Debian"), \
                        patch.dict(os.environ, env, clear=True), \
                        patch.object(testgate.sys, "argv", ["testgate.py", *args]), \
                        patch.object(testgate.sys, "stdout", io.StringIO()), \
                        patch("builtins.input", side_effect=answers), \
                        patch.object(testgate, "wsl_repo_path", return_value="/repo with spaces"), \
                        patch.object(testgate, "start_suite", side_effect=fake_suite) as launch:
                    self.assertEqual(testgate.main(), 0)
                wsl, bat = launch.call_args_list
                self.assertEqual(wsl.args[0][:3], ["wsl.exe", "--distribution", distro])
                self.assertIn('ROUTERFW_TEST_JOBS="$3"', wsl.args[0][6])
                self.assertEqual(wsl.args[0][-2:], [jobs, locale])
                self.assertIn('SYS_LANG="$4"', wsl.args[0][6])
                self.assertEqual(bat.args[1]["ROUTERFW_TEST_JOBS"], jobs)
                self.assertEqual(bat.args[1]["SYS_LANG"], locale)


if __name__ == "__main__":
    unittest.main()
