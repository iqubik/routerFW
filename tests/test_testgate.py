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

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts/testgate.py"
SPEC = importlib.util.spec_from_file_location("routerfw_testgate", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
testgate = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", [str(MODULE_PATH.parents[1]), *sys.path]):
    SPEC.loader.exec_module(testgate)


class TestgateTests(unittest.TestCase):
    def test_wsl_ci_mode_only_adds_the_native_tester_flag(self):
        normal = testgate.wsl_suite_command("/repo with spaces", "log", "4", "RU", "1")
        ci = testgate.wsl_suite_command("/repo with spaces", "log", "4", "RU", "1", ci=True)
        self.assertEqual(ci, normal + ["--ci"])
        self.assertEqual(normal[-5:], ["testgate", "/repo with spaces", "log", "4", "RU"])
        self.assertIn('exec bash ./scripts/tester.sh "${@:5}"', normal[6])

    def test_direct_batch_console_command_matches_only_this_full_path(self):
        batch = r"C:\Lab & tools\testgate.bat"
        direct = r'C:\Windows\System32\cmd.exe /c ""C:\Lab & tools\testgate.bat" "'
        self.assertTrue(testgate.directly_started_batch(direct, batch))
        self.assertTrue(testgate.directly_started_batch(
            r'"C:\Windows\System32\cmd.exe" /d /s /C "c:\lab & tools\TESTGATE.BAT"', batch))
        for command in (
            r'cmd /c testgate.bat',
            r'cmd /c call "C:\Lab & tools\testgate.bat"',
            r'cmd /k "C:\Lab & tools\testgate.bat"',
            r'cmd /c "C:\Lab & tools\testgate.bat" --jobs 4',
            r'cmd /c "C:\Lab & tools\testgate.bat" & echo done',
            r'cmd /c "C:\Other\testgate.bat"',
        ):
            with self.subTest(command=command):
                self.assertFalse(testgate.directly_started_batch(command, batch))

    def test_pause_only_with_own_interactive_console_not_ci_or_terminal(self):
        batch = r"C:\Lab\testgate.bat"
        env = {"ROUTERFW_TESTGATE_BATCH": batch,
               "ROUTERFW_TESTGATE_CMDLINE": f'cmd.exe /c ""{batch}" "'}
        def should_pause(count, *, stdin=True, stdout=True, extra_env=None, args=()):
            kernel = Mock(GetConsoleProcessList=Mock(return_value=count))
            from ctypes import c_ulong
            ctypes = Mock(windll=Mock(kernel32=kernel), c_ulong=c_ulong)
            import sys
            with (patch.dict(sys.modules, {"ctypes": ctypes}),
                  patch.object(testgate.os, "name", "nt"),
                  patch.object(testgate.sys, "argv", ["testgate.py", *args]),
                  patch.object(testgate.sys, "stdin", Mock(isatty=lambda: stdin)),
                  patch.object(testgate.sys, "stdout", Mock(isatty=lambda: stdout)),
                  patch.dict(os.environ, env | (extra_env or {}), clear=True)):
                return testgate.owns_fresh_console()
        self.assertTrue(should_pause(2))
        self.assertFalse(should_pause(3))
        self.assertFalse(should_pause(0))
        self.assertFalse(should_pause(2, stdin=False))
        self.assertFalse(should_pause(2, stdout=False))
        self.assertFalse(should_pause(2, extra_env={"CI": "true"}))
        self.assertFalse(should_pause(2, extra_env={"GITHUB_ACTIONS": "true"}))
        self.assertFalse(should_pause(2, args=("--jobs", "4")))

    def test_console_pause_keeps_success_failure_and_interrupt_status(self):
        for status in (0, 1, 130):
            with self.subTest(status=status), patch.object(testgate, "owns_fresh_console", return_value=True),                     patch.object(testgate, "main", return_value=status) as main,                     patch("builtins.input", side_effect=EOFError) as prompt:
                self.assertEqual(testgate.console_main(), status)
                main.assert_called_once_with()
                prompt.assert_called_once()
        with (patch.object(testgate, "owns_fresh_console", return_value=False),
              patch.object(testgate, "main", return_value=7),
              patch("builtins.input") as prompt):
            self.assertEqual(testgate.console_main(), 7)
            prompt.assert_not_called()

    def test_menu_environment_cannot_change_runtime_title_or_color_contracts(self):
        polluted = {
            "PATH": "fixture-search-path", "SystemRoot": r"C:\Windows",
            "ROUTERFW_TEST_BASH": "chosen-bash", "ROUTERFW_PYTHON_EXE": "chosen-python",
            "ROUTERFW_TEST_POWERSHELL": "chosen-powershell",
            "C_VAL": "\x1b[92m", "L_CLEAN_HEADER": "menu", "RUNTIME_FORCE": "docker",
            "ROUTERFW_RUNTIME": "docker", "VER_NUM": "4.80", "WINDOW_TITLE": "menu-title",
            "MODE_TITLE": "menu-mode", "SYS_LANG": "RU", "ROUTERFW_TEST_LOG": "wrong.log",
            "ROUTERFW_TEST_COMPOSE_PROVIDER": "standalone", "ROUTERFW_TEST_MODE": "1",
        }
        with patch.dict(os.environ, polluted, clear=True):
            actual = {k.upper(): v for k, v in testgate.suite_environment().items()}
        self.assertEqual(actual, {
            "PATH": "fixture-search-path", "SYSTEMROOT": r"C:\Windows",
            "ROUTERFW_TEST_BASH": "chosen-bash", "ROUTERFW_PYTHON_EXE": "chosen-python",
            "ROUTERFW_TEST_POWERSHELL": "chosen-powershell",
        })

    def test_explicit_color_survives_wsl_pipe_but_auto_and_never_do_not(self):
        for mode, tty, expected in (("auto", False, False), ("always", False, True),
                                    ("auto", True, True), ("never", True, False)):
            with self.subTest(mode=mode, tty=tty), patch.dict(os.environ, {}, clear=True),                     patch.object(testgate, "enable_ansi", return_value=tty),                     patch.object(testgate.sys, "stdout", io.StringIO()) as output:
                self.assertEqual(testgate.color_enabled(mode), expected)
                testgate.emit("bat", "[FAIL] fixture", ansi=testgate.color_enabled(mode))
                self.assertEqual("\x1b[31m" in output.getvalue(), expected)
        with patch.dict(os.environ, {"NO_COLOR": "1"}),                 patch.object(testgate, "enable_ansi", return_value=True):
            self.assertFalse(testgate.color_enabled("auto"))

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
        self.assertIsNone(testgate.parse_summary(iter([valid, *(["ordinary output"] * 300), valid])))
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
            command = 'cmd.exe /d /c scripts\\tester.bat "BOM Signature"'
        elif shutil.which("bash"):
            command = ["bash", "./scripts/tester.sh", "Shell Syntax"]
        else:
            self.skipTest("Native Bash not available")
        with tempfile.TemporaryDirectory() as work:
            for lang in ("RU", "EN", "FA", "ZH"):
                path = Path(work) / (lang + ".log")
                with self.subTest(lang=lang):
                    result = subprocess.run(
                        command, cwd=MODULE_PATH.parents[1], check=False, capture_output=True,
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

    def test_color_stops_after_status_and_test_name_is_gray(self):
        for status, color in (("[OK]", "32"), ("[FAIL]", "31"), ("[SKIP]", "33")):
            with self.subTest(status=status), patch.object(testgate.sys, "stdout", io.StringIO()) as output:
                testgate.emit("bat", status + " expected FAIL: sample", ansi=True)
                self.assertEqual(
                    output.getvalue(),
                    f"\x1b[36m[BAT]\x1b[0m \x1b[{color}m{status}\x1b[0m"
                    "\x1b[90m expected FAIL: sample\x1b[0m\n",
                )
        with patch.object(testgate.sys, "stdout", io.StringIO()) as output:
            testgate.emit("wsl", "details contain [FAIL] (plain text)", ansi=True)
            self.assertEqual(output.getvalue(), "\x1b[35m[WSL]\x1b[0m details contain [FAIL] (plain text)\n")

    def test_compact_keeps_progress_status_and_diagnostics(self):
        for hidden in ("", "--- Test: help ---", "[TIME] 25 ms | help", "[TOP] 25 ms | help",
                       "=== passed: 1, failed: 0 ==="):
            self.assertIsNone(testgate.compact_line(hidden), hidden)
        self.assertEqual(testgate.compact_line("--- Check: Python Regression Suite ---"),
                         "[RUN] Python Regression Suite")
        for shown in ("[FAIL] example", "[OK] invalid flag rejected", "[SKIP] no container",
                      "Traceback (most recent call last):", "  unexpected failure output"):
            self.assertEqual(testgate.compact_line(shown), shown)

    def test_compact_timing_pairs_exact_label_inside_each_suite(self):
        results = testgate.CompactResults()
        self.assertEqual(results.feed("bat", "[OK] help"), [])
        self.assertEqual(results.feed("wsl", "[FAIL] help (expected exit 0, got 1)"), [])
        self.assertEqual(results.feed("wsl", "[TIME] 19 ms | help"),
                         [("[FAIL] help (expected exit 0, got 1)", 19)])
        self.assertEqual(results.feed("bat", "[TIME] 23 ms | help "),
                         [("[OK] help", 23)])
        self.assertEqual(results.feed("bat", "[OK] second"), [])
        self.assertEqual(results.feed("bat", "[TIME] 23 ms | third"),
                         [("[OK] second", None), ("[TIME] 23 ms | third", None)])
        self.assertEqual(results.feed("wsl", "[OK] no clock"), [])
        self.assertEqual(results.flush("wsl"), [("[OK] no clock", None)])
        self.assertEqual(results.flush("bat"), [])
        self.assertEqual(results.feed("bat", "[OK] before summary"), [])
        self.assertEqual(results.feed("bat", "[ROUTERFW_TEST_SUMMARY v1] pass=1 fail=0"),
                         [("[OK] before summary", None)])

    def test_only_duration_and_status_are_colored_and_plain_mode_keeps_duration(self):
        for ansi, expected in (
                (False, "[BAT] [OK] help  1.234 s\n"),
                (True, "\x1b[36m[BAT]\x1b[0m \x1b[32m[OK]\x1b[0m"
                       "\x1b[90m help\x1b[0m  \x1b[36m1.234 s\x1b[0m\n")):
            with patch.object(testgate.sys, "stdout", io.StringIO()) as output:
                testgate.emit("bat", "[OK] help", ansi=ansi, milliseconds=1234)
                self.assertEqual(output.getvalue(), expected)
        with patch.object(testgate.sys, "stdout", io.StringIO()) as output:
            testgate.emit("wsl", "[UNIT TIME] 15 ms | t", ansi=True)
            self.assertTrue(output.getvalue().endswith("[UNIT TIME] \x1b[36m15 ms\x1b[0m | t\n"))

    def test_stream_keeps_full_log_and_returns_child_exit_even_if_quiet(self):
        root = MODULE_PATH.parents[1]
        with tempfile.TemporaryDirectory() as work:
            for mode in ("0", "1"):
                log = Path(work) / (mode + ".log")
                result = subprocess.run(
                    [sys.executable, "-B", str(root / "tests" / "stream_test_output.py"), str(log),
                     sys.executable, "-B", "-c",
                     "import os, sys; assert 'ROUTERFW_TEST_COMPACT' not in os.environ; "
                     "print('[UNIT TIME] 2 ms | sample'); "
                     "print('traceback sentinel'); sys.exit(7)"],
                    env={**os.environ, "ROUTERFW_TEST_COMPACT": mode},
                    capture_output=True, timeout=15, check=False,
                )
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertIn(b"traceback sentinel", result.stdout)
                self.assertEqual(b"[UNIT TIME]" in result.stdout, mode == "0")
                self.assertIn(b"[UNIT TIME]", log.read_bytes())
                self.assertIn(b"traceback sentinel", log.read_bytes())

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

    def test_machine_summary_requires_matching_native_log_for_each_platform(self):
        record = "[ROUTERFW_TEST_SUMMARY v1] pass=1 fail=0\n"
        for bad_suite, bad_log in (
            (None, None), ("bat", None), ("wsl", None),
            ("wsl", record.replace("pass=1", "pass=2")),
            ("bat", "=== Total: 1 OK, 0 FAIL ===\n"),
            ("bat", record + record),
        ):
            with self.subTest(suite=bad_suite, log=bad_log), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                folder = root / "artifacts" / "testgate" / "fixture"
                folder.mkdir(parents=True)

                def fake_suite(command, env):
                    if command[0] == "wsl.exe":
                        suite, native = "wsl", folder / "tester.sh.native.md"
                        self.assertEqual(command[-3], native.relative_to(root).as_posix())
                    else:
                        suite, native = "bat", folder / "tester.bat.native.md"
                        self.assertEqual(env["ROUTERFW_TEST_LOG"], str(native))
                    body = bad_log if suite == bad_suite else record
                    if body is not None:
                        native.write_text("full log\n" + body, encoding="utf-8")
                    return Mock(stdout=iter(["compact log\n", record]), wait=lambda: 0)

                with (patch.object(testgate, "ROOT", root),
                      patch.object(testgate, "artifact_dir", return_value=folder),
                      patch.object(testgate, "wsl_repo_path", return_value="/repo"),
                      patch.object(testgate, "start_suite", side_effect=fake_suite),
                      patch.object(testgate.sys, "stdout", io.StringIO()) as output):
                    self.assertEqual(testgate.main(["--lang=EN", "--color=never"]),
                                     int(bad_suite is not None), output.getvalue())
                for suite, ext in (("bat", "bat"), ("wsl", "sh")):
                    # При сбое оставляем оба свидетельства, а не затираем поток.
                    log = (folder / f"tester.{ext}.md").read_text(encoding="utf-8")
                    self.assertEqual(log, ("compact log\n" if suite == bad_suite else "full log\n") + record)
                    native = folder / f"tester.{ext}.native.md"
                    self.assertEqual(native.exists(), suite == bad_suite and bad_log is not None)

    def test_conditional_bat_and_wsl_job_budgets(self):
        for logical, expected in ((2, (4, 4)), (8, (4, 4)), (10, (6, 4)),
                                  (12, (8, 4)), (32, (8, 4))):
            with self.subTest(logical=logical):
                self.assertEqual(testgate.suite_job_limits(None, logical), expected)
                self.assertEqual(testgate.suite_job_limits(2, logical), (2, 2))

    def test_parallel_suite_limit_is_shared_with_bat_and_wsl(self):
        cases = [
            ([], {}, [], "4", "Debian", "RU"),
            (["--verbose"], {}, [], "4", "Debian", "RU"),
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
                        patch.object(testgate.os, "cpu_count", return_value=8), \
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
                self.assertIn("ROUTERFW_REQUIRE_PYTHON_TESTS=1", wsl.args[0][6])
                self.assertEqual(bat.args[1]["ROUTERFW_TEST_JOBS"], jobs)
                compact = "0" if "--verbose" in args else "1"
                self.assertIn(f"ROUTERFW_TEST_COMPACT={compact}", wsl.args[0][6])
                self.assertEqual(bat.args[1]["ROUTERFW_TEST_COMPACT"], compact)
                self.assertEqual(bat.args[1]["SYS_LANG"], locale)


if __name__ == "__main__":
    unittest.main()
