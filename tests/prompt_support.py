"""Drive a prompt fixture one answer at a time through anonymous pipes."""

import queue
import subprocess
import threading
import time


def run_prompt(command, *, cwd, env, exchanges, timeout):
    """Wait for each prompt before sending its reply; close stdin after the last."""
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0) as child:
        output = bytearray()
        events = queue.Queue()
        deadline = time.monotonic() + timeout

        def read_output():
            try:
                # Это FileIO (bufsize=0). Передаём доступный блок, не ставим
                # отдельное событие в очередь для каждого байта цветного меню.
                for chunk in iter(lambda: child.stdout.read(4096), b""):
                    events.put(chunk)
            finally:
                events.put(None)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        remaining = iter(exchanges)
        step = next(remaining, None)
        start = 0

        def time_left():
            return max(0, deadline - time.monotonic())

        try:
            if step is None:
                child.stdin.close()
            while (chunk := events.get(timeout=time_left())) is not None:
                output.extend(chunk)
                while step is not None:
                    prompt, reply = step
                    found = output.find(prompt, start)
                    if found < 0:
                        # Маркер может пересечь границу двух блоков. Ранее
                        # проверенную часть лога повторно не сканируем.
                        start = max(start, len(output) - len(prompt) + 1)
                        break
                    child.stdin.write(reply)
                    child.stdin.flush()
                    start = found + len(prompt)
                    step = next(remaining, None)
                    if step is None:
                        child.stdin.close()
            status = child.wait(timeout=time_left())
            if step is not None:
                raise AssertionError(f"Child exited before prompt {step[0]!r}: {bytes(output)!r}")
            return subprocess.CompletedProcess(command, status, bytes(output), b"")
        except (queue.Empty, subprocess.TimeoutExpired) as error:
            raise AssertionError(f"Prompt fixture timed out at {step!r}: {bytes(output)!r}") from error
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            reader.join(timeout=1)
