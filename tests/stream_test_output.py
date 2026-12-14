#!/usr/bin/env python3
"""Передаём вывод тестового процесса в консоль и UTF-8-журнал без буферизации пачки."""
import os
import re
import subprocess
import sys


def main(args):
    if sys.version_info < (3, 10):
        print('ROUTERFW_TEST_PYTHON_REQUIRES_3_10', file=sys.stderr)
        return 2
    if len(args) < 2:
        print("Usage: stream_test_output.py LOG COMMAND [ARG ...]", file=sys.stderr)
        return 2
    path, *command = args
    compact = os.environ.pop("ROUTERFW_TEST_COMPACT", "") == "1"
    # Сливаем потоки в дочернем процессе, чтобы порядок ошибок в двух копиях совпадал.
    with open(path, "ab") as log, subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    ) as child:
        try:
            assert child.stdout is not None
            for line in child.stdout:
                log.write(line)
                log.flush()
                # Скрываем только машинные строки замеров, не traceback и не сводку.
                if compact and re.match(rb"^\[UNIT (?:TIME|TOP)\] [0-9]+ ms \| ", line):
                    continue
                sys.stdout.buffer.write(line)
                sys.stdout.buffer.flush()
            return child.wait()
        except BaseException:
            child.kill()
            raise


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
