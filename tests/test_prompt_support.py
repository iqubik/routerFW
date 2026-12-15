"""Chunked prompt transport retains exact matching and interactive ordering."""
import os
from pathlib import Path
import sys
import unittest

from prompt_support import run_prompt

ROOT = Path(__file__).resolve().parents[1]


class PromptSupportTests(unittest.TestCase):
    def call_probe(self, code, steps):
        return run_prompt([sys.executable, "-B", "-c", code], cwd=ROOT, env=dict(os.environ),
                          exchanges=steps, timeout=10)

    def test_fragmented_and_repeated_prompts_with_suffix(self):
        # Граница 4096 посреди маркера; за вторым приглашением есть текст в том же потоке.
        code = ("import sys; out=sys.stdout.buffer; raw=sys.stdin.buffer; "
                "out.write(b'x'*4094+b'GO' + b'!tail'); out.flush(); first=raw.readline(); "
                "out.write(b'<here>GO!more'); out.flush(); second=raw.readline(); "
                "out.write(first+second)")
        process = self.call_probe(code, [(b"GO!", b"one\n"), (b"GO!", b"two\n")])
        self.assertEqual(process.returncode, 0)
        self.assertTrue(process.stdout.endswith(b"GO!moreone\ntwo\n"))

    def test_preprinted_prompts_can_use_two_answers_without_waiting_on_another_read(self):
        code = ("import sys; out=sys.stdout.buffer; raw=sys.stdin.buffer; "
                "out.write(b'ONE:TWO:tail'); out.flush(); out.write(raw.read())")
        process = self.call_probe(code, [(b"ONE:", b"a\n"), (b"TWO:", b"b\n")])
        self.assertEqual(process.stdout, b"ONE:TWO:taila\nb\n")

    def test_missing_prompt_is_not_success_on_eof(self):
        with self.assertRaisesRegex(AssertionError, "exited before prompt"):
            self.call_probe("print('incomplete')", [(b"EXPECTED", b"no\n")])
