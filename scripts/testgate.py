#!/usr/bin/env python3
"""Run the Windows and WSL test suites side by side and archive their logs."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
import ntpath
from datetime import datetime
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from system.lang.operator import (
    add_locale_option, configure_redirected_utf8, language, locale_option, print_frame, text, using_locale,
)


WSL_DISTRO = os.environ.get("ROUTERFW_TESTGATE_WSL_DISTRO", "Debian")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
SUITE_DRAIN_SECONDS = 12
SUMMARY_TAG = "[ROUTERFW_TEST_SUMMARY"
SUMMARY_RE = re.compile(r"\[ROUTERFW_TEST_SUMMARY v1\] pass=([0-9]{1,10}) fail=([0-9]{1,10})")
LEGACY_SUMMARY_RE = re.compile(
    r"={2,3}\s*(?:Итого|Total):?\s*([0-9]{1,10})\s+OK,\s*([0-9]{1,10})\s+FAIL\s*===",
    re.IGNORECASE,
)
STATUS_RE = re.compile(r"^(\[(?:OK|FAIL|ERROR|WARN|SKIP|RUN)\])(?=\s|$)")
CHECK_RE = re.compile(r"^--- (?:Test|Check): (.+) ---$")
TIMING_RE = re.compile(r"^\[TIME\] (\d+) ms \| (.+)$")
COLORS = {
    "bat": "\x1b[36m",
    "wsl": "\x1b[35m",
    "ok": "\x1b[32m",
    "fail": "\x1b[31m",
    "warn": "\x1b[33m",
    "gray": "\x1b[90m",
    "reset": "\x1b[0m",
}


class SummaryCapture:
    """Track every machine record, including ones before a large log tail."""

    def __init__(self):
        self.machine_count = 0
        self.machine = None
        self.legacy = None

    def add(self, line: str) -> None:
        clean = ANSI_RE.sub("", line).strip()
        if clean.startswith(SUMMARY_TAG):
            self.machine_count += 1
            if self.machine_count == 1 and (m := SUMMARY_RE.fullmatch(clean)):
                self.machine = (int(m[1]), int(m[2]))
        elif m := LEGACY_SUMMARY_RE.fullmatch(clean):
            self.legacy = (int(m[1]), int(m[2]))

    def result(self) -> tuple[int, int] | None:
        if self.machine_count:
            return self.machine if self.machine_count == 1 else None
        return self.legacy


def parse_summary(lines: Iterable[str], *, require_machine: bool = False) -> tuple[int, int] | None:
    summary = SummaryCapture()
    for line in lines:
        summary.add(line)
    if require_machine and not summary.machine_count:
        return None
    return summary.result()


def suite_passed(code: int, counts: tuple[int, int] | None) -> bool:
    return code == 0 and counts is not None and counts[0] > 0 and counts[1] == 0


def result_label(passed: bool) -> str:
    return text("gate_pass") if passed else text("gate_fail")


STATUS_COLORS = {"[OK]": "ok", "[FAIL]": "fail", "[ERROR]": "fail",
                 "[WARN]": "warn", "[SKIP]": "warn", "[RUN]": "gray"}


def compact_line(line: str) -> str | None:
    if (not line or TIMING_RE.fullmatch(line)
            or line.startswith(("[TOP] ", "Slowest checks (up to 5):", "Slowest Python tests (up to 5):"))):
        return None
    if match := CHECK_RE.fullmatch(line):
        # Короткие проверки сообщают результат сами; длинному Python-набору нужен старт.
        return "[RUN] " + match[1] if match[1] == "Python Regression Suite" else None
    if line.startswith("=== ") and line.endswith(" ==="):
        # Итог обеих платформ ниже; заголовки оставляем только для двух реальных секций.
        return line if line in {"=== routerFW Bash test suite ===",
                               "=== Project Health Checks ==="} else None
    if line == "== routerFW Windows test suite ===":
        return line
    return line


def enable_ansi() -> bool:
    if not sys.stdout.isatty():
        return False
    if os.name != "nt":
        return True
    try:
        import ctypes

        handle = ctypes.windll.kernel32.GetStdHandle(-11)
        mode = ctypes.c_uint()
        if not ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(ctypes.windll.kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def artifact_dir() -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = ROOT / "artifacts" / "testgate" / stamp
    candidate = base
    suffix = 2
    while True:
        try:
            candidate.mkdir(parents=True, exist_ok=False)
            return candidate
        except FileExistsError:
            candidate = Path(f"{base}_{suffix:02d}")
            suffix += 1


def wsl_repo_path() -> str:
    result = subprocess.run(
        ["wsl.exe", "--distribution", WSL_DISTRO, "--exec", "wslpath", "-a", str(ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise RuntimeError(detail or text("gate_wslpath_exit", code=result.returncode))
    return result.stdout.strip()


# Тесты должны видеть настройки ОС и явные замены инструментов, но не
# переменные открытого меню Builder (цвета, выбранный движок, заголовок).
SUITE_ENV_KEYS = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "ALLUSERSPROFILE", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME",
    "HOMEDRIVE", "HOMEPATH", "USERNAME", "USERDOMAIN", "COMPUTERNAME",
    "TEMP", "TMP", "TMPDIR", "PSMODULEPATH", "OS", "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432",
    "CI", "GITHUB_ACTIONS", "ROUTERFW_PYTHON_EXE", "ROUTERFW_TEST_BASH",
    "ROUTERFW_TEST_POWERSHELL",
})


def suite_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key.upper() in SUITE_ENV_KEYS}


def color_enabled(mode: str) -> bool:
    # Мост WSL может представить реальный терминал Windows как pipe.
    # Его вызывающая оболочка знает, когда надо оставить ANSI-последовательности.
    if mode == "always":
        return True
    return mode == "auto" and not os.environ.get("NO_COLOR") and enable_ansi()


def start_suite(command: list[str], env: dict[str, str] | None = None) -> subprocess.Popen[str]:
    return subprocess.Popen(
        command,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )


def stream_suite(
    name: str,
    process: subprocess.Popen[str],
    events: queue.Queue[tuple[str, str | Exception | None]],
) -> None:
    try:
        assert process.stdout is not None
        for line in process.stdout:
            events.put((name, line))
    except Exception as error:
        events.put((name, error))
    finally:
        events.put((name, None))


def wait_suite(
    name: str,
    process: subprocess.Popen[str],
    started: float,
    finished: dict[str, tuple[int, float]],
) -> None:
    code = process.wait()
    finished[name] = code, time.perf_counter() - started


def slowest_tests(timings: list[tuple[int, str, str]]) -> list[str]:
    return [
        f"{milliseconds / 1000:.3f} s | {suite.upper()} | {label}"
        for milliseconds, suite, label in sorted(timings, key=lambda row: -row[0])[:5]
    ]


class CompactResults:
    """Pair only consecutive result/timing records within the same tester."""

    def __init__(self):
        self.pending: dict[str, tuple[str, str]] = {}

    def flush(self, suite: str) -> list[tuple[str, int | None]]:
        if suite in self.pending:
            line, _ = self.pending.pop(suite)
            return [(line, None)]
        return []

    def feed(self, suite: str, line: str) -> list[tuple[str, int | None]]:
        line = line.rstrip()
        if not line:
            return []
        if match := TIMING_RE.fullmatch(line):
            pending = self.pending.get(suite)
            if pending is not None and pending[1] == match[2]:
                del self.pending[suite]
                return [(pending[0], int(match[1]))]
            # Не приписываем замер соседней проверке; редкая отдельная запись остаётся видимой.
            return self.flush(suite) + [(line, None)]
        rows = self.flush(suite)
        if line.lstrip().startswith(SUMMARY_TAG):
            return rows
        if match := re.fullmatch(r"\[(OK|FAIL)\] (.+)", line):
            label = (re.sub(r" \(expected exit \d+, got \d+\)$", "", match[2])
                     if match[1] == "FAIL" else match[2])
            self.pending[suite] = (line, label)
            return rows
        visible = compact_line(line)
        return rows if visible is None else rows + [(visible, None)]


def color_duration(value: str, ansi: bool) -> str:
    return f"{COLORS['bat']}{value}{COLORS['reset']}" if ansi else value


def emit(name: str, line: str, *, ansi: bool, milliseconds: int | None = None) -> None:
    clean = ANSI_RE.sub("", line.rstrip("\r\n"))
    prefix = f"[{name.upper()}]"
    suffix = "  " + color_duration(f"{milliseconds / 1000:.3f} s", ansi) if milliseconds is not None else ""
    if not ansi:
        print(f"{prefix} {clean}{suffix}", flush=True)
        return
    reset = COLORS["reset"]
    # Платформа и статус окрашиваются отдельно, название теста остаётся серым.
    prefix = f"{COLORS[name]}{prefix}{reset}"
    if match := STATUS_RE.match(clean):
        token = match[1]
        print(f"{prefix} {COLORS[STATUS_COLORS[token]]}{token}{reset}"
              f"{COLORS['gray']}{clean[match.end():]}{reset}{suffix}", flush=True)
    elif match := re.match(r"^(\[(?:UNIT )?(?:TIME|TOP)\] )(\d+ ms)(?= \| )", clean):
        print(f"{prefix} {match[1]}{color_duration(match[2], ansi)}{clean[match.end():]}", flush=True)
    else:
        print(f"{prefix} {clean}{suffix}", flush=True)


def save_summary(
    directory: Path,
    results: dict[str, tuple[int, tuple[int, int] | None]],
    elapsed: dict[str, float],
    total_elapsed: float,
    distro_error: str | None,
    slowest: list[str],
) -> bool:
    lines = [
        f"# Testgate — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        text("gate_report_distro", distro=WSL_DISTRO),
        "",
        text("gate_report_columns"),
        "|---|---:|---:|---:|---:|",
    ]
    all_ok = True
    for name in ("bat", "wsl"):
        code, summary = results[name]
        counts = summary if summary is not None else ("—", "—")
        lines.append(f"| `{name}` | {code} | {counts[0]} | {counts[1]} | {format_duration(elapsed[name])} |")
        all_ok &= suite_passed(code, summary)
    if distro_error:
        lines.extend(["", text("gate_report_wsl_error"), "", f"```text\n{distro_error}\n```"])
    if slowest:
        lines.extend(["", "### " + text("gate_slowest"), "", *(f"- {line}" for line in slowest)])
    lines.extend([
        "",
        text("gate_report_elapsed", duration=format_duration(total_elapsed)),
        text("gate_report_result", result=result_label(all_ok)),
        "",
    ])
    (directory / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    return all_ok


def format_duration(seconds: float) -> str:
    total, milliseconds = divmod(max(0, round(seconds * 1000)), 1000)
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{milliseconds:03d}"


def main(argv: list[str] | None = None) -> int:
    with using_locale(locale_option(argv)):
        return _run(argv)


def wsl_suite_command(linux_root, log, jobs, locale, compact, *, ci=False):
    """Use one suite command for terminal and menu callers; CI profile is opt-in."""
    return [
        "wsl.exe", "--distribution", WSL_DISTRO, "--exec", "bash", "-lc",
        'cd -- "$1" && ROUTERFW_TEST_JOBS="$3" ROUTERFW_TEST_LOG="$2" SYS_LANG="$4" '
        f'ROUTERFW_TEST_COMPACT={compact} ROUTERFW_REQUIRE_PYTHON_TESTS=1 '
        'exec bash ./scripts/tester.sh "${@:5}"',
        "testgate", linux_root, log, jobs, locale,
        *(["--ci"] if ci else []),
    ]


def suite_job_limits(requested: int | None, logical_cpu: int) -> tuple[int, int]:
    """Return BAT/WSL budgets; an explicit value overrides both lanes."""
    if requested is not None:
        return requested, requested
    # BAT запускает много коротких PowerShell/cmd процессов и заканчивает позже.
    # На крупных ПК отдаём ему свободные слоты, не разгоняя WSL одновременно.
    return max(4, min(8, logical_cpu - 4)), 4


def _run(argv: list[str] | None) -> int:
    global WSL_DISTRO
    parser = argparse.ArgumentParser(description=text("gate_desc"))
    add_locale_option(parser)
    parser.add_argument("--wsl-distro", default=WSL_DISTRO, help=text("gate_help_distro", default=WSL_DISTRO))
    parser.add_argument("--jobs", type=int, default=os.environ.get("ROUTERFW_TEST_JOBS"),
                        help=text("gate_help_jobs"))
    parser.add_argument("--color", choices=("auto", "always", "never"), default="auto",
                        help=text("gate_help_color"))
    parser.add_argument("--ci", action="store_true", default=os.environ.get("ROUTERFW_TESTGATE_CI") == "1",
                        help=text("gate_help_ci"))
    parser.add_argument("--verbose", action="store_true", help=text("gate_help_verbose"))
    parser.add_argument("--menu", action="store_true", help=text("gate_help_menu"))
    parser.add_argument("--no-header", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.menu:
        try:
            print_frame(text("gate_menu_title"), color=color_enabled(args.color))
            args.wsl_distro = input(text("gate_menu_distro", distro=args.wsl_distro) + " ").strip() or args.wsl_distro
            limits = suite_job_limits(args.jobs, os.cpu_count() or 1)
            shown_jobs = str(limits[0]) if limits[0] == limits[1] else f"BAT {limits[0]} / WSL {limits[1]}"
            jobs = input(text("gate_menu_jobs", jobs=shown_jobs) + " ").strip()
            if jobs:
                args.jobs = int(jobs)
            if input(text("gate_menu_confirm") + " ").strip().lower() not in {"y", "д"}:
                return 0
        except (EOFError, KeyboardInterrupt):
            return 130
        except ValueError:
            parser.error(text("gate_jobs_invalid"))
    if args.jobs is not None and args.jobs < 1:
        parser.error(text("gate_jobs_invalid"))
    WSL_DISTRO = args.wsl_distro
    ansi = color_enabled(args.color)
    artifacts = artifact_dir()
    if not args.menu and not args.no_header and sys.stdout.isatty():
        print_frame(text("gate_menu_title"), color=ansi)
    print(text("gate_logs", path=artifacts), flush=True)
    gate_started = time.perf_counter()
    bat_jobs, wsl_jobs = map(str, suite_job_limits(args.jobs, os.cpu_count() or 1))
    suite_locale = language()
    compact = "0" if args.verbose else "1"

    results: dict[str, tuple[int, tuple[int, int] | None]] = {}
    elapsed = {"bat": 0.0, "wsl": 0.0}
    started: dict[str, float] = {}
    processes: dict[str, subprocess.Popen[str]] = {}
    finished: dict[str, tuple[int, float]] = {}
    waiters: list[threading.Thread] = []
    timings: list[tuple[int, str, str]] = []
    summaries = {name: SummaryCapture() for name in ("bat", "wsl")}
    stream_errors: set[str] = set()
    log_paths = {
        "bat": artifacts / "tester.bat.md",
        "wsl": artifacts / "tester.sh.md",
    }
    log_handles = {name: path.open("w", encoding="utf-8", newline="") for name, path in log_paths.items()}
    native_logs = {
        name: path.with_suffix(".native.md") for name, path in log_paths.items()
    }
    distro_error = None

    def launch(name: str, command: list[str], env: dict[str, str] | None = None) -> None:
        started[name] = time.perf_counter()
        process = processes[name] = start_suite(command, env)
        waiter = threading.Thread(
            target=wait_suite, args=(name, process, started[name], finished), daemon=True,
        )
        waiter.start()
        waiters.append(waiter)

    try:
        try:
            linux_root = wsl_repo_path()
            wsl_command = wsl_suite_command(linux_root, native_logs["wsl"].relative_to(ROOT).as_posix(),
                                            wsl_jobs, suite_locale, compact, ci=args.ci)
            launch("wsl", wsl_command, suite_environment())
            emit("wsl", text("gate_wsl_start", distro=WSL_DISTRO), ansi=ansi)
        except (OSError, RuntimeError) as error:
            distro_error = str(error)
            results["wsl"] = (1, None)
            message = "[FAIL] " + text("gate_wsl_failed", error=distro_error)
            log_handles["wsl"].write(f"[WSL] {message}\n")
            log_handles["wsl"].flush()
            emit("wsl", message, ansi=ansi)

        try:
            launch(
                "bat", ["cmd.exe", "/d", "/c", "call", r"scripts\tester.bat"],
                suite_environment() | {"ROUTERFW_TEST_LOG": str(native_logs["bat"]),
                              "ROUTERFW_TEST_JOBS": bat_jobs, "SYS_LANG": suite_locale,
                              "ROUTERFW_TEST_COMPACT": compact},
            )
            emit("bat", text("gate_bat_start"), ansi=ansi)
        except OSError as error:
            results["bat"] = (1, None)
            message = "[FAIL] " + text("gate_bat_failed", error=error)
            log_handles["bat"].write(f"[BAT] {message}\n")
            log_handles["bat"].flush()
            emit("bat", message, ansi=ansi)

        events: queue.Queue[tuple[str, str | Exception | None]] = queue.Queue()
        threads = [
            threading.Thread(target=stream_suite, args=(name, process, events), daemon=True)
            for name, process in processes.items()
        ]
        readers = dict(zip(processes, threads))
        for thread in threads:
            thread.start()

        active = set(processes)
        compact_results = CompactResults()
        last_visible = time.monotonic()
        exits: dict[str, float] = {}
        while active:
            now = time.monotonic()
            for suite in tuple(active):
                if (suite in finished and readers[suite].is_alive()
                        and now - exits.setdefault(suite, now) >= SUITE_DRAIN_SECONDS):
                    # Потомок Windows может удерживать pipe после завершения
                    # тестера. Не ждём бесконечно EOF от чужого дескриптора.
                    active.discard(suite)
                    for visible, duration in compact_results.flush(suite):
                        emit(suite, visible, ansi=ansi, milliseconds=duration)
                    stream_errors.add(suite)
                    emit(suite, "[FAIL] " + text("gate_stream_timeout"), ansi=ansi)
            if not active:
                break
            try:
                name, line = events.get(timeout=0.2)
            except queue.Empty:
                if not args.verbose and time.monotonic() - last_visible >= 10:
                    print(text("gate_running", duration=format_duration(time.perf_counter() - gate_started)),
                          flush=True)
                    last_visible = time.monotonic()
                continue
            if name not in active:
                continue
            if line is None or isinstance(line, Exception):
                for visible, duration in compact_results.flush(name):
                    emit(name, visible, ansi=ansi, milliseconds=duration)
            if line is None:
                active.discard(name)
                continue
            if isinstance(line, Exception):
                stream_errors.add(name)
                emit(name, "[FAIL] " + text("gate_stream_read", error=line), ansi=ansi)
                continue
            clean = ANSI_RE.sub("", line.rstrip("\r\n"))
            if match := TIMING_RE.fullmatch(clean):
                timings.append((int(match[1]), name, match[2].rstrip()))
            # Полный вывод сохраняет сам тестер; резервная копия потока буферизуется.
            log_handles[name].write(line)
            summaries[name].add(clean)
            rows = ([(clean, None)] if not clean.lstrip().startswith(SUMMARY_TAG) else []) \
                if args.verbose else compact_results.feed(name, clean)
            for visible, duration in rows:
                emit(name, visible, ansi=ansi, milliseconds=duration)
                last_visible = time.monotonic()

        for waiter in waiters:
            waiter.join()
        for name, (code, duration) in finished.items():
            results[name] = (code or int(name in stream_errors), summaries[name].result())
            elapsed[name] = duration
    except KeyboardInterrupt:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
        for process in processes.values():
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for name, process in processes.items():
            elapsed[name] = finished.get(name, (0, time.perf_counter() - started[name]))[1]
            results[name] = (process.returncode or 1, summaries[name].result())
        print("\n[WARN] " + text("gate_interrupted"), flush=True)
        return_code = 130
    finally:
        for handle in log_handles.values():
            handle.close()

    for name, source in native_logs.items():
        # У тестера с машинной сводкой полный журнал обязателен: в компактном
        # потоке нет деталей. Старые тестеры могли писать только в консоль.
        required = summaries[name].machine_count > 0
        if (required or source.is_file()) and name not in stream_errors and "return_code" not in locals():
            code, streamed = results[name]
            try:
                if source.is_symlink() or not source.is_file():
                    raise ValueError(f"{source.name}: {text('gate_stream_mismatch')}")
                with source.open(encoding="utf-8", errors="replace") as native:
                    disk = parse_summary(native, require_machine=required)
                if streamed is None or disk != streamed:
                    raise ValueError(text("gate_stream_mismatch"))
                source.replace(log_paths[name])
            except (OSError, ValueError) as error:
                results[name] = (code or 1, streamed)
                emit(name, "[FAIL] " + text("gate_stream_read", error=error), ansi=ansi)

    total_elapsed = time.perf_counter() - gate_started
    slowest = slowest_tests(timings)
    if "return_code" in locals():
        all_ok = False
    else:
        all_ok = save_summary(artifacts, results, elapsed, total_elapsed, distro_error, slowest)
        return_code = 0 if all_ok else 1

    if slowest:
        inline = [color_duration(row.partition(" | ")[0], ansi) + " | " + row.partition(" | ")[2]
                  for row in slowest]
        print(text("gate_slowest"), *inline, sep="\n", flush=True)
    final_lines = []
    for name in ("bat", "wsl"):
        code, summary = results.get(name, (1, None))
        display = (text("gate_counts", passed=summary[0], failed=summary[1])
                   if summary is not None else text("gate_no_summary"))
        color = COLORS["ok"] if suite_passed(code, summary) else COLORS["fail"]
        final_lines.append((
            f"{color}[{name.upper()}]{COLORS['reset']}" if ansi else f"[{name.upper()}]",
            " " + text("gate_suite_result", code=code, counts=display,
                       duration=format_duration(elapsed[name])),
        ))
    label = result_label(all_ok)
    message = text("gate_result", result=label, duration=format_duration(total_elapsed), path=artifacts)
    if ansi and message.startswith(label):
        color = COLORS["ok"] if all_ok else COLORS["fail"]
        message = f"{color}{label}{COLORS['reset']}{message[len(label):]}"
    for prefix, body in final_lines:
        print(f"{prefix}{body}", flush=True)
    print(message, flush=True)
    return return_code


def directly_started_batch(command: str, batch: str) -> bool:
    # Explorer запускает cmd /c с полным путём и может добавить второй слой кавычек.
    # Не принимаем call, цепочку команд, произвольные аргументы или cmd /k.
    match = re.fullmatch(r'\s*(?:"[^"]+"|\S+)\s+(?:/[dsq]\s+)*/c\s+(.+?)\s*',
                         command, flags=re.IGNORECASE)
    if not match or not ntpath.isabs(batch):
        return False
    target = match[1].strip(' "\t')
    return ntpath.isabs(target) and ntpath.normcase(target) == ntpath.normcase(batch)


def owns_fresh_console() -> bool:
    if (os.name != "nt" or len(sys.argv) != 1 or os.environ.get("CI")
            or os.environ.get("GITHUB_ACTIONS")
            or not sys.stdin or not sys.stdin.isatty()
            or not sys.stdout or not sys.stdout.isatty()):
        return False
    if not directly_started_batch(os.environ.get("ROUTERFW_TESTGATE_CMDLINE", ""),
                                  os.environ.get("ROUTERFW_TESTGATE_BATCH", "")):
        return False
    # В новом окне только cmd и Python. В существующей консоли есть ещё
    # родительская оболочка; даже cmd /c там не должен останавливать скрипт.
    try:
        import ctypes
        pids = (ctypes.c_ulong * 3)()
        return ctypes.windll.kernel32.GetConsoleProcessList(pids, len(pids)) == 2
    except (AttributeError, ImportError, OSError):
        return False


def console_main() -> int:
    wait_at_end = owns_fresh_console()
    try:
        return main()
    finally:
        if wait_at_end:
            try:
                input(text("gate_close_window") + " ")
            except (EOFError, KeyboardInterrupt, OSError):
                pass


if __name__ == "__main__":
    configure_redirected_utf8()
    raise SystemExit(console_main())
