#!/usr/bin/env python3
"""Тест поточной передачи вывода и сохранения ненулевого кода тестов."""
from pathlib import Path
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

import temp_support

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests" / "stream_test_output.py"


class TestOutputStreaming(unittest.TestCase):
    def test_log_and_terminal_receive_progress_before_worker_exits(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            log = folder / "test log"
            log.write_bytes(b"existing header\n")
            program = r"""
from pathlib import Path
from time import monotonic, sleep
import sys
print('[UNIT START] test-fixture')
deadline = monotonic() + 8
while not Path('continue').exists():
    if monotonic() >= deadline:
        sys.exit(22)
    sleep(.01)
print('failure details', file=sys.stderr)
sys.exit(23)
"""
            with subprocess.Popen(
                [sys.executable, "-B", str(SCRIPT), str(log), sys.executable, "-B", "-u", "-c", program],
                cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            ) as process:
                seen = queue.Queue()
                reader = threading.Thread(target=lambda: seen.put(process.stdout.readline()), daemon=True)
                reader.start()
                try:
                    first = seen.get(timeout=8)
                    self.assertEqual(first.rstrip(), b"[UNIT START] test-fixture")
                    self.assertIsNone(process.poll())
                    self.assertEqual(log.read_bytes().splitlines(), [
                        b"existing header", b"[UNIT START] test-fixture",
                    ])
                finally:
                    (folder / "continue").touch()
                reader.join(2)
                remainder = process.communicate(timeout=10)[0]
                self.assertEqual(process.returncode, 23)
                self.assertEqual(remainder.rstrip(), b"failure details")
                self.assertEqual(log.read_bytes().splitlines()[-1], b"failure details")

    @unittest.skipIf(os.name == "nt", "Bash smoke is exercised on Linux/WSL")
    def test_container_smoke_streams_before_worker_finishes(self):
        for runtime, compact, fixture_exit in (("docker", "0", 0), ("podman", "1", 23)):
            with self.subTest(runtime=runtime), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                for name in ("scripts/tester.sh", "tests/test_tmp.sh", "system/version.env",
                             *(f"system/lang/{lang}.env" for lang in ("ru", "en", "fa", "zh"))):
                    dst = root / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / name, dst)
                (root / "_Builder.sh").write_text(
                    r"""#!/usr/bin/env bash
IFS=' ' read -r project_flag project operation remainder <<< "$ROUTERFW_TEST_COMPOSE_ARGS"
case "$operation" in
  build)
    if [[ $ROUTERFW_TEST_COMPOSE_BASE == system/docker-compose.yaml ]]; then
      printf 'fixture-apt-progress\n'
      for ((i=0;i<200;i++)); do
        [[ ! -e continue ]] || break
        sleep .05
      done
      [[ -e continue ]] || exit 22
      if [[ $FIXTURE_EXIT != 0 ]]; then
        printf 'fixture-failure-details\n' >&2
        exit "$FIXTURE_EXIT"
      fi
    fi
    ;;
  run)
    if [[ $ROUTERFW_TEST_COMPOSE_BASE == system/docker-compose.yaml ]]; then
      dir="firmware_output/imagebuilder/$project"
      touch "$dir/.routerfw-output-test"
    else
      dir="$HOST_OUTPUT_DIR"
      printf 'ok\n' > "$dir/result.txt"
    fi
    printf 'glibc 2.39\n' > "$dir/glibc.txt"
    ;;
esac
""", encoding="utf-8",
                )
                env = dict(os.environ, ROUTERFW_TEST_COMPACT=compact,
                           FIXTURE_EXIT=str(fixture_exit), TERM="dumb")
                env.pop("ROUTERFW_TEST_LOG", None)
                label = runtime.title() + " Smoke"
                with subprocess.Popen(
                    ["bash", "./scripts/tester.sh", label], cwd=root, env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                ) as proc:
                    lines = queue.Queue()
                    def collect():
                        for line in proc.stdout:
                            lines.put(line)
                        lines.put(b"")
                    reader = threading.Thread(target=collect, daemon=True)
                    reader.start()
                    seen = []
                    try:
                        expected = b"fixture-apt-progress" if compact == "0" else (
                            f"[SMOKE] {runtime} | Image Builder: build image".encode()
                        )
                        while True:
                            row = lines.get(timeout=12)
                            self.assertTrue(row, b"".join(seen))
                            seen.append(row)
                            if expected in row:
                                break
                        self.assertIsNone(proc.poll())
                        if compact == "1":
                            # Этап показан, но подробности успешной сборки не печатаются.
                            self.assertNotIn(b"fixture-apt-progress", b"".join(seen))
                    finally:
                        (root / "continue").touch()
                        try:
                            proc.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait(timeout=5)
                            raise
                        reader.join(2)
                    seen.extend(iter(lines.get_nowait, b""))
                    output = b"".join(seen)
                log = (root / "tmp/tester_log_lin.md").read_bytes()
                self.assertEqual(log.count(b"fixture-apt-progress"), 1)
                self.assertEqual(output.count(b"fixture-apt-progress"), 1)
                self.assertIn(f" ms | {label}".encode(), log)
                if fixture_exit:
                    self.assertEqual(proc.returncode, 1, output)
                    self.assertIn(b"expected exit 0, got 23", output)
                    self.assertIn(b"fixture-failure-details", output)
                    self.assertIn(b"pass=0 fail=1", log)
                else:
                    self.assertEqual(proc.returncode, 0, output)
                    self.assertIn(b"Modern builder glibc invariant OK", log)
                    self.assertIn(b"pass=1 fail=0", log)
