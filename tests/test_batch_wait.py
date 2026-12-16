"""Контракт ожидания записей BAT-воркера, в том числе с перенаправленным stdin."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import temp_support

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Ожидание воркеров выполняется Windows PowerShell")
class BatchWaitTests(unittest.TestCase):
    def test_waits_for_done_marker_not_partial_output(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            (scratch / "6.done").touch()
            (scratch / "7.rc").write_text("0;12:30:01.00;12:30:01.05", encoding="ascii")
            command = ["powershell.exe", "-NoProfile", "-NonInteractive",
                       "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tests/wait_batch_jobs.ps1"),
                       "-TaskDir", work, "-First", "6", "-Count", "2", "-TimeoutMs", "100"]
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1, result)
            self.assertIn(b"7.done", result.stderr)
            self.assertNotIn(b"6.done", result.stderr)
            (scratch / "7.done").touch()
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result)

    def test_native_cli_quotes_filters_and_parallel_exit_status(self):
        # Подменяем только полезную нагрузку. Реальные фильтры, .cmd, ожидание,
        # журнал и итог обязаны отличать пробелы от отсутствия аргумента.
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            (scratch / "tests").mkdir()
            (scratch / "scripts").mkdir()
            (scratch / "system" / "lang").mkdir(parents=True)
            for item in ("system/version.env", *(f"system/lang/{lang}.env" for lang in ("ru", "en", "fa", "zh"))):
                (scratch / item).write_bytes((ROOT / item).read_bytes())
            user_profile = scratch / "profiles" / "user.conf"
            user_profile.parent.mkdir()
            user_profile.write_bytes(b'PKGS="keep"\n')
            for item in ("tests/wait_batch_jobs.ps1", "scripts/python_runtime.bat"):
                (scratch / item).write_bytes((ROOT / item).read_bytes())
            source = (ROOT / "scripts/tester.bat").read_text(encoding="utf-8")
            for label, code in (("Compose Wrapper Docker", 23), ("Compose Wrapper Podman", 0)):
                prefix = f'call :run_ps 0 "{label}" '
                old, = [line for line in source.splitlines() if line.startswith(prefix)]
                self.assertIn(old, source.split('set "PARALLEL_PS=1"', 1)[1]
                              .split('set "PARALLEL_PS="', 1)[0])
                source = source.replace(old, prefix + f'"Write-Host marker{code}; exit {code}"')
            (scratch / "scripts/tester.bat").write_bytes(source.replace("\n", "\r\n").encode())
            (scratch / "_Builder.bat").write_bytes(
                b'@echo off\r\nif exist "profiles\\user.conf" exit /b 91\r\nif "%~2"=="   " echo whitespace-%~1\r\nexit /b 1\r\n'
            )
            # В обоих режимах обязаны сохранить вывод в журнале; при сбое
            # диагностика остаётся и в консоли. Число сценариев и код те же.
            for compact in ("0", "1"):
                log = scratch / f"tester-{compact}.log"
                with self.subTest(compact=compact):
                    p = subprocess.run(
                        'cmd.exe /d /c scripts\\tester.bat "build (no id)" "build spaces" "edit spaces" '
                        '"--state -> profile not found" "Compose Wrapper Docker" "Compose Wrapper Podman"',
                        cwd=scratch, stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                        env={**os.environ, "ROUTERFW_TEST_LOG": str(log),
                             "ROUTERFW_TEST_JOBS": "2", "ROUTERFW_TEST_COMPACT": compact},
                    )
                    self.assertEqual(p.returncode, 1, p)
                    self.assertEqual(user_profile.read_bytes(), b'PKGS="keep"\n')
                    self.assertFalse((scratch / "custom_files").exists())
                    native = log.read_bytes()
                    for output in (p.stdout, native):
                        for token in (b"marker23", b"[FAIL] Compose Wrapper Docker", b"got 23",
                                      b"[OK] Compose Wrapper Podman",
                                      b"[ROUTERFW_TEST_SUMMARY v1] pass=5 fail=1"):
                            self.assertEqual(output.count(token), 1, (token, output))
                        self.assertEqual(output.count(b"[TIME]"), 6, output)
                    for token in (b"whitespace-edit", b"whitespace-build", b"marker0"):
                        self.assertEqual(native.count(token), 1, native)
                        self.assertEqual(p.stdout.count(token), int(compact == "0"), p.stdout)

    def test_async_python_phase_overlaps_cli_and_preserves_failure(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            paths = ("tests/wait_batch_jobs.ps1", "tests/start_batch_phase.ps1",
                     "tests/stream_test_output.py",
                     "scripts/python_runtime.bat", "system/version.env",
                     *(f"system/lang/{lang}.env" for lang in ("ru", "en", "fa", "zh")))
            for item in paths:
                to = scratch / item
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes((ROOT / item).read_bytes())
            source = (ROOT / "scripts/tester.bat").read_text(encoding="utf-8")
            declarations = ("call :run ", "call :run_env ", "call :run_ps ")
            keep = ('call :run 0 "help" ', 'call :run_ps 0 "Python Regression Suite" ')
            lines = [line for line in source.splitlines()
                     if not line.lstrip().startswith(declarations) or line.lstrip().startswith(keep)]
            (scratch / "scripts/tester.bat").write_bytes(("\r\n".join(lines) + "\r\n").encode())
            (scratch / "_Builder.bat").write_bytes(
                b'@echo off\r\n"%ROUTERFW_PYTHON_EXE%" -B "%ROUTERFW_FIXTURE_ROOT%\\tests\\cli_handshake.py"\r\n'
                b'exit /b %ERRORLEVEL%\r\n'
            )
            handshake = (
                "import os, time\n"
                "from pathlib import Path\n"
                "root = Path(os.environ['ROUTERFW_FIXTURE_ROOT'])\n"
                "def meet(ours, theirs):\n"
                "    (root / ours).touch()\n"
                "    deadline = time.monotonic() + 8\n"
                "    while not (root / theirs).exists():\n"
                "        assert time.monotonic() < deadline, 'Both phases must start together'\n"
                "        time.sleep(0.015)\n"
            )
            (scratch / "tests/cli_handshake.py").write_text(
                handshake + "meet('cli.ready', 'python.ready')\n", encoding="utf-8")
            (scratch / "tests/run_unittest.py").write_text(
                handshake + "assert os.environ['ROUTERFW_TEST_JOBS'] == '8'\n"
                "assert not Path(os.environ['ROUTERFW_TEST_NATIVE_DONE']).exists()\n"
                "meet('python.ready', 'cli.ready')\n"
                "print('[UNIT TIME] 1 ms | test_probe.TestProbe.test_once')\n"
                "print('async-python-marker')\n"
                "raise SystemExit(23)\n", encoding="utf-8")
            log = scratch / "tester.log"
            env = dict(os.environ, ROUTERFW_TEST_LOG=str(log), ROUTERFW_TEST_JOBS="8",
                       ROUTERFW_TEST_COMPACT="1", ROUTERFW_PYTHON_EXE=sys.executable,
                       ROUTERFW_FIXTURE_ROOT=work)
            result = subprocess.run(["cmd.exe", "/d", "/c", "scripts\\tester.bat"],
                                    cwd=scratch, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1, result)
            full = log.read_bytes()
            for output in (result.stdout, full):
                for token in (b"async-python-marker", b"[OK] help", b"[FAIL] Python Regression Suite",
                              b"got 23", b"[ROUTERFW_TEST_SUMMARY v1] pass=1 fail=1"):
                    self.assertEqual(output.count(token), 1, (token, output))
                self.assertEqual(output.count(b"[TIME]"), 2, output)
            self.assertNotIn(b"[UNIT TIME]", result.stdout)
            self.assertEqual(full.count(b"[UNIT TIME]"), 1, full)
