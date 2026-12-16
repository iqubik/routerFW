"""The gate must not count empty discovery or a missing interpreter as success."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import temp_support

ROOT = Path(__file__).resolve().parents[1]


class PythonGateTests(unittest.TestCase):
    def test_runner_suppresses_bytecode_in_itself_and_child_processes(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "tests"
            folder.mkdir()
            runner = folder / "run_unittest.py"
            shutil.copyfile(ROOT / "tests/run_unittest.py", runner)
            # Встроенный Python может выставлять ignore_environment. Проверяем
            # реальный импорт с диска в дочернем процессе, а не только флаги.
            (folder / "child_probe.py").write_text("value = 42\n", encoding="utf-8")
            (folder / "test_sample.py").write_text(
                "import os, subprocess, sys, unittest\n"
                "class Probe(unittest.TestCase):\n"
                "    def test_child(self):\n"
                "        self.assertEqual(os.environ.get('PYTHONDONTWRITEBYTECODE'), '1')\n"
                "        code = 'import sys; sys.path.insert(0, \"tests\"); import child_probe; print(child_probe.value)'\n"
                "        output = subprocess.check_output([sys.executable, '-c', code])\n"
                "        self.assertEqual(output.strip(), b'42')\n",
                encoding="utf-8",
            )
            clean_env = dict(os.environ)
            clean_env.pop("PYTHONDONTWRITEBYTECODE", None)
            clean_env.pop("PYTHONPYCACHEPREFIX", None)
            result = subprocess.run([sys.executable, str(runner)], cwd=work, env=clean_env,
                                    capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(list(folder.rglob("*.pyc")))

    def test_isolated_discovery_counts_real_successes(self):
        for body, expected in (
            ("", 1),
            ("self.skipTest('not available')", 1),
            ("self.fail('failure')", 1),
            ("self.assertEqual(2 + 2, 4)", 0),
            ("with self.subTest(case=1): self.skipTest('skip')\n"
             "        with self.subTest(case=2): self.assertTrue(True)", 0),
        ):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as work:
                tests = Path(work) / "tests"
                tests.mkdir()
                runner = tests / "run_unittest.py"
                shutil.copyfile(ROOT / "tests/run_unittest.py", runner)
                if body:
                    (tests / "test_sample.py").write_text(
                        "import unittest\nclass Sample(unittest.TestCase):\n"
                        f"    def test_sample(self):\n        {body}\n", encoding="utf-8")
                result = subprocess.run([sys.executable, "-B", str(runner)], cwd=work,
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, expected, result.stderr)
                if not body or body.startswith("self.skipTest"):
                    self.assertIn(b"no passing tests", result.stderr)

    @unittest.skipUnless((os.cpu_count() or 1) > 1, "requires at least two workers")
    def test_isolated_modules_keep_ids_failures_and_serial_fixtures(self):
        # Имена двух разрешённых модулей, но код и весь репозиторий синтетические.
        # Любой пропущенный тест или потерянный статус меняет итог дочернего gate.
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "tests"
            folder.mkdir()
            runner = folder / "run_unittest.py"
            shutil.copyfile(ROOT / "tests/run_unittest.py", runner)

            def invoke(bodies, expected):
                for name, body in bodies.items():
                    (folder / f"{name}.py").write_text(
                        "import os, unittest\nfrom pathlib import Path\n"
                        "class Probe(unittest.TestCase):\n"
                        "    def test_probe(self):\n"
                        "        Path(__name__).write_text(str(os.getpid()), encoding='ascii')\n"
                        "        import locale, sys\n"
                        "        self.assertEqual(sys.flags.utf8_mode, 1)\n"
                        "        self.assertEqual(locale.getpreferredencoding(False).lower(), 'utf-8')\n"
                        "        self.assertEqual(sys.stdout.encoding.lower(), 'utf-8')\n"
                        f"        {body}\n", encoding="utf-8")
                env = dict(os.environ, ROUTERFW_TEST_JOBS="4")
                env.pop("PYTHONIOENCODING", None)
                with subprocess.Popen(
                    [sys.executable, "-X", "utf8", "-B", str(runner)], cwd=work, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, env=env,
                ) as proc:
                    try:
                        output, _ = proc.communicate(timeout=20)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        raise
                self.assertEqual(proc.returncode, expected, output)
                for name in bodies:
                    worker = int((Path(work) / name).read_text(encoding="ascii"))
                    self.assertEqual(worker == proc.pid, name == "test_serial", output)
                return output

            bodies = {"test_cli_surface": "self.assertTrue(True)",
                      "test_locale_launchers": "self.skipTest('platform')",
                      "test_serial": "self.skipTest('platform')"}
            output = invoke(bodies, 0)
            ids = [row.split(b" | ")[-1] for row in output.splitlines()
                   if row.startswith(b"[UNIT TIME]")]
            self.assertCountEqual(ids, [f"{name}.Probe.test_probe".encode() for name in bodies])
            self.assertIn(b"Ran 3 tests", output)
            self.assertIn(b"OK (skipped=2)", output)
            bodies["test_cli_surface"] = "self.skipTest('platform')"
            self.assertIn(b"no passing tests", invoke(bodies, 1))
            bodies.update(test_cli_surface="with self.subTest(case=1): self.fail('worker failure')",
                          test_locale_launchers="raise RuntimeError('worker error')",
                          test_serial="self.assertTrue(True)")
            output = invoke(bodies, 1)
            self.assertIn(b"worker failure", output)
            self.assertIn(b"worker error", output)
            self.assertIn(b"FAILED (failures=1, errors=1)", output)

    def test_runner_rejects_repeated_test_that_masks_missing_test(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "tests"
            folder.mkdir()
            runner = folder / "run_unittest.py"
            shutil.copyfile(ROOT / "tests/run_unittest.py", runner)
            (folder / "test_sample.py").write_text(
                "import unittest\n"
                "class Probe(unittest.TestCase):\n"
                "    def test_a(self): pass\n"
                "    def test_b(self): pass\n"
                "class WrongSuite(unittest.TestSuite):\n"
                "    def run(self, result, debug=False):\n"
                "        return unittest.TestSuite([Probe('test_a'), Probe('test_a')]).run(result, debug)\n"
                "def load_tests(loader, tests, pattern):\n"
                "    return WrongSuite([Probe('test_a'), Probe('test_b')])\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(runner)], cwd=work,
                                    env=dict(os.environ, ROUTERFW_TEST_JOBS="1"), capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(b"Ran 2 tests", result.stderr)
            self.assertIn(b"inventory mismatch", result.stderr)
            self.assertIn(b"test_sample.Probe.test_b", result.stderr)

    def test_scheduler_reuses_only_completed_slots_and_preserves_every_module(self):
        from concurrent.futures import FIRST_COMPLETED, Future
        from types import SimpleNamespace
        from unittest.mock import patch
        import run_unittest as gate

        # Управляем порядком завершения без sleep: после выхода CLI в Windows
        # очередь должна получить сразу два свободных слота, но не раньше.
        self.assertEqual(len(gate.ISOLATED), len(set(gate.ISOLATED)))
        names = (*gate.ISOLATED[:8], "test_batch_wait")
        self.assertIn("test_cli_surface", names)
        modules = {name: [name + ".Fixture.test_once"] for name in names}
        for platform, jobs in (("nt", 4), ("posix", 4), ("nt", 2)):
            with self.subTest(platform=platform, jobs=jobs):
                active = {}
                windows_pair = platform == "nt" and jobs >= 4
                batches = []

                def submit(worker, name, ids, scratch, slots):
                    self.assertIs(worker, gate.run_module)
                    self.assertEqual(ids, modules[name])
                    nested = (windows_pair and name == "test_cli_surface"
                              or platform == "nt" and name == "test_batch_wait")
                    self.assertEqual(slots, 2 if nested else 1)
                    task = Future()
                    active[task] = (name, slots)
                    self.assertLessEqual(sum(cost for _, cost in active.values()), jobs)
                    return task

                def finish_one(tasks, return_when):
                    self.assertEqual(return_when, FIRST_COMPLETED)
                    self.assertEqual(set(tasks), set(active))
                    batches.append(len(tasks))
                    task = next(iter(active))
                    name, _ = active.pop(task)
                    task.set_result(name)
                    return {task}, set(active)

                with (patch.object(gate, "os", SimpleNamespace(name=platform)),
                      patch("concurrent.futures.wait", finish_one)):
                    output = list(gate.scheduled_results(SimpleNamespace(submit=submit), modules, jobs))
                self.assertCountEqual(output, names)
                if windows_pair:
                    self.assertEqual(output[:3], ["test_cli_surface", "test_profile_pickers", "test_locale_launchers"])
                self.assertEqual(batches[:2], [jobs - int(windows_pair), jobs])
                self.assertFalse(active)

    def test_scheduler_reclaims_native_slots_only_after_completion(self):
        from concurrent.futures import FIRST_COMPLETED, Future
        from types import SimpleNamespace
        from unittest.mock import patch
        import run_unittest as gate

        with tempfile.TemporaryDirectory() as work:
            marker = Path(work) / "native.done"
            names = gate.ISOLATED[:12]
            modules = {name: [name + ".Fixture.test_once"] for name in names}
            active = {}
            reserved_peaks = []

            def submit(worker, name, ids, scratch, slots):
                self.assertIs(worker, gate.run_module)
                self.assertEqual(ids, modules[name])
                task = Future()
                active[task] = (name, slots)
                self.assertLessEqual(sum(cost for _, cost in active.values()), 8 if marker.exists() else 6)
                return task

            def finish_one(tasks, return_when):
                self.assertEqual(return_when, FIRST_COMPLETED)
                self.assertEqual(set(tasks), set(active))
                reserved_peaks.append(sum(cost for _, cost in active.values()))
                task = next(iter(active))
                name, _ = active.pop(task)
                task.set_result(name)
                marker.touch()
                return {task}, set(active)

            with (patch.object(gate, "os", SimpleNamespace(name="nt")),
                  patch("concurrent.futures.wait", finish_one)):
                output = list(gate.scheduled_results(SimpleNamespace(submit=submit), modules, 8, marker))
            self.assertCountEqual(output, names)
            self.assertEqual(reserved_peaks[:2], [6, 8])

    @unittest.skipIf(os.name == "nt", "Bash harness is exercised on Linux/WSL")
    def test_missing_python_does_not_count_as_pass(self):
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            probe = scratch / "python3"
            probe.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            probe.chmod(0o755)
            for args, required, ci, expected in (
                ([], "1", "", 1), (["--ci"], "0", "", 1),
                ([], "0", "true", 1), ([], "0", "", 0),
            ):
                with self.subTest(args=args, required=required, ci=ci):
                    env = dict(os.environ, CI=ci, ROUTERFW_REQUIRE_PYTHON_TESTS=required,
                               ROUTERFW_TEST_LOG=str(scratch / "harness.log"),
                               PATH=str(scratch) + os.pathsep + os.environ["PATH"])
                    result = subprocess.run(
                        ["bash", "./scripts/tester.sh", *args, "Python Regression Suite", "Shell Syntax"],
                        cwd=ROOT, env=env, capture_output=True, timeout=20)
                    self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
                    self.assertNotIn(b"[OK] Python Regression Suite", result.stdout)
                    self.assertIn(f"pass=1 fail={expected}".encode(), result.stdout)
