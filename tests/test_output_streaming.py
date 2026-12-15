#!/usr/bin/env python3
"""Тест поточной передачи вывода и сохранения ненулевого кода тестов."""
from pathlib import Path
import queue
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
