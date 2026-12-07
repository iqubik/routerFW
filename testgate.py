#!/usr/bin/env python3
"""Run the Windows and WSL test suites side by side and archive their logs."""

from __future__ import annotations

import argparse
from datetime import datetime
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time

from system.lang.operator import (
    add_locale_option, configure_redirected_utf8, language, locale_option, text, using_locale,
)


ROOT = Path(__file__).resolve().parent
WSL_DISTRO = os.environ.get("ROUTERFW_TESTGATE_WSL_DISTRO", "Debian")
ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
SUMMARY_TAG = "[ROUTERFW_TEST_SUMMARY"
SUMMARY_RE = re.compile(r"\[ROUTERFW_TEST_SUMMARY v1\] pass=([0-9]{1,10}) fail=([0-9]{1,10})")
LEGACY_SUMMARY_RE = re.compile(
    r"={2,3}\s*(?:Итого|Total):?\s*([0-9]{1,10})\s+OK,\s*([0-9]{1,10})\s+FAIL\s*===",
    re.IGNORECASE,
)
TIMING_RE = re.compile(r"^\[TIME\] (\d+) ms \| (.+)$")
COLORS = {
    "bat": "\x1b[36m",
    "wsl": "\x1b[35m",
    "ok": "\x1b[32m",
    "fail": "\x1b[31m",
    "warn": "\x1b[33m",
    "reset": "\x1b[0m",
}


def parse_summary(lines: list[str]) -> tuple[int, int] | None:
    cleaned = [ANSI_RE.sub("", line).strip() for line in lines]
    records = [line for line in cleaned if line.startswith(SUMMARY_TAG)]
    if records:
        # Never let a legacy line mask a broken or ambiguous machine record.
        match = SUMMARY_RE.fullmatch(records[0]) if len(records) == 1 else None
        return (int(match[1]), int(match[2])) if match else None
    for line in reversed(cleaned):
        if match := LEGACY_SUMMARY_RE.fullmatch(line):
            return int(match[1]), int(match[2])
    return None


def suite_passed(code: int, counts: tuple[int, int] | None) -> bool:
    return code == 0 and counts is not None and counts[0] > 0 and counts[1] == 0


def result_label(passed: bool) -> str:
    return text("gate_pass") if passed else text("gate_fail")


def line_color(line: str) -> str | None:
    text = ANSI_RE.sub("", line).upper()
    if "[FAIL]" in text or "FAIL:" in text or "FAILED (" in text:
        return COLORS["fail"]
    if "[OK]" in text or "PASSED" in text or " OK," in text:
        return COLORS["ok"]
    if "[WARN]" in text or "[SKIP]" in text or "WARNING" in text:
        return COLORS["warn"]
    return None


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
    events: queue.Queue[tuple[str, str | None]],
) -> None:
    assert process.stdout is not None
    for line in process.stdout:
        events.put((name, line))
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


def emit(name: str, line: str, *, ansi: bool) -> str:
    text = ANSI_RE.sub("", line.rstrip("\r\n"))
    suite_color = COLORS[name]
    status_color = line_color(text)
    color = status_color or suite_color
    if ansi:
        print(f"{color}[{name.upper()}] {text}{COLORS['reset']}", flush=True)
    else:
        print(f"[{name.upper()}] {text}", flush=True)
    return text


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


def _run(argv: list[str] | None) -> int:
    global WSL_DISTRO
    parser = argparse.ArgumentParser(description=text("gate_desc"))
    add_locale_option(parser)
    parser.add_argument("--wsl-distro", default=WSL_DISTRO, help=text("gate_help_distro", default=WSL_DISTRO))
    parser.add_argument("--jobs", type=int, default=os.environ.get("ROUTERFW_TEST_JOBS", "4"),
                        help=text("gate_help_jobs"))
    parser.add_argument("--menu", action="store_true", help=text("gate_help_menu"))
    args = parser.parse_args(argv)
    if args.menu:
        try:
            print(text("gate_menu_title"))
            args.wsl_distro = input(text("gate_menu_distro", distro=args.wsl_distro) + " ").strip() or args.wsl_distro
            jobs = input(text("gate_menu_jobs", jobs=args.jobs) + " ").strip()
            if jobs:
                args.jobs = int(jobs)
            if input(text("gate_menu_confirm") + " ").strip().lower() not in {"y", "д"}:
                return 0
        except (EOFError, KeyboardInterrupt):
            return 130
        except ValueError:
            parser.error(text("gate_jobs_invalid"))
    if args.jobs < 1:
        parser.error(text("gate_jobs_invalid"))
    WSL_DISTRO = args.wsl_distro
    ansi = enable_ansi()
    artifacts = artifact_dir()
    print(text("gate_logs", path=artifacts), flush=True)
    gate_started = time.perf_counter()
    suite_jobs = str(args.jobs)
    suite_locale = language()

    results: dict[str, tuple[int, tuple[int, int] | None]] = {}
    elapsed = {"bat": 0.0, "wsl": 0.0}
    started: dict[str, float] = {}
    processes: dict[str, subprocess.Popen[str]] = {}
    finished: dict[str, tuple[int, float]] = {}
    waiters: list[threading.Thread] = []
    timings: list[tuple[int, str, str]] = []
    tails: dict[str, list[str]] = {"bat": [], "wsl": []}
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
            wsl_command = [
                "wsl.exe", "--distribution", WSL_DISTRO, "--exec", "bash", "-lc",
                'cd -- "$1" && ROUTERFW_TEST_JOBS="$3" ROUTERFW_TEST_LOG="$2" SYS_LANG="$4" exec bash ./tester.sh',
                "testgate", linux_root, native_logs["wsl"].relative_to(ROOT).as_posix(), suite_jobs, suite_locale,
            ]
            launch("wsl", wsl_command)
            emit("wsl", text("gate_wsl_start", distro=WSL_DISTRO), ansi=ansi)
        except (OSError, RuntimeError) as error:
            distro_error = str(error)
            results["wsl"] = (1, None)
            message = f"[WSL] {text('gate_wsl_failed', error=distro_error)}\n"
            log_handles["wsl"].write(message)
            log_handles["wsl"].flush()
            print(f"{COLORS['fail'] if ansi else ''}{message.rstrip()}{COLORS['reset'] if ansi else ''}", flush=True)

        try:
            launch(
                "bat", ["cmd.exe", "/d", "/c", "call", "tester.bat"],
                os.environ | {"ROUTERFW_TEST_LOG": str(native_logs["bat"]),
                              "ROUTERFW_TEST_JOBS": suite_jobs, "SYS_LANG": suite_locale},
            )
            emit("bat", text("gate_bat_start"), ansi=ansi)
        except OSError as error:
            results["bat"] = (1, None)
            message = f"[BAT] {text('gate_bat_failed', error=error)}\n"
            log_handles["bat"].write(message)
            log_handles["bat"].flush()
            print(f"{COLORS['fail'] if ansi else ''}{message.rstrip()}{COLORS['reset'] if ansi else ''}", flush=True)

        events: queue.Queue[tuple[str, str | None]] = queue.Queue()
        threads = [
            threading.Thread(target=stream_suite, args=(name, process, events), daemon=True)
            for name, process in processes.items()
        ]
        for thread in threads:
            thread.start()

        active = set(processes)
        while active:
            try:
                name, line = events.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                active.discard(name)
                continue
            clean = ANSI_RE.sub("", line.rstrip("\r\n"))
            if not clean.lstrip().startswith(SUMMARY_TAG):
                emit(name, line, ansi=ansi)
            if match := TIMING_RE.fullmatch(clean):
                timings.append((int(match[1]), name, match[2].rstrip()))
            log_handles[name].write(line)
            log_handles[name].flush()
            tails[name].append(clean)
            if len(tails[name]) > 250:
                del tails[name][0]

        for waiter in waiters:
            waiter.join()
        for name, (code, duration) in finished.items():
            results[name] = (code, parse_summary(tails[name]))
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
            results[name] = (process.returncode or 1, parse_summary(tails[name]))
        print("\n[WARN] " + text("gate_interrupted"), flush=True)
        return_code = 130
    finally:
        for handle in log_handles.values():
            handle.close()

    for name, source in native_logs.items():
        if source.is_file():
            source.replace(log_paths[name])

    total_elapsed = time.perf_counter() - gate_started
    slowest = slowest_tests(timings)
    if "return_code" in locals():
        all_ok = False
    else:
        all_ok = save_summary(artifacts, results, elapsed, total_elapsed, distro_error, slowest)
        return_code = 0 if all_ok else 1

    if slowest:
        print(text("gate_slowest"), *slowest, sep="\n", flush=True)
    final_lines = []
    for name in ("bat", "wsl"):
        code, summary = results.get(name, (1, None))
        display = (text("gate_counts", passed=summary[0], failed=summary[1])
                   if summary is not None else text("gate_no_summary"))
        color = COLORS["ok"] if suite_passed(code, summary) else COLORS["fail"]
        final_lines.append((
            color if ansi else "",
            f"[{name.upper()}] " + text("gate_suite_result", code=code, counts=display,
                                     duration=format_duration(elapsed[name])),
            COLORS["reset"] if ansi else "",
        ))
    final_lines.append((
        COLORS["ok"] if all_ok and ansi else (COLORS["fail"] if ansi else ""),
        text("gate_result", result=result_label(all_ok),
             duration=format_duration(total_elapsed), path=artifacts),
        COLORS["reset"] if ansi else "",
    ))
    for prefix, message, suffix in final_lines:
        print(f"{prefix}{message}{suffix}", flush=True)
    return return_code


if __name__ == "__main__":
    configure_redirected_utf8()
    raise SystemExit(main())
