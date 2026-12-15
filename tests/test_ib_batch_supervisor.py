"""Exercise the mass IB watchdog with local processes and no Docker daemon."""
import os
import re
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "_Builder.sh"


@unittest.skipIf(os.name == "nt" or not shutil.which("ps"), "requires POSIX ps and Bash process groups")
class BatchSupervisorTests(unittest.TestCase):
    def test_cleanup_warning_retains_success_and_is_distinct_from_failed_build(self):
        launcher = SCRIPT.read_text(encoding="utf-8")
        cleanup = launcher.split("\nib_batch_compose_down() {\n", 1)[1].split(
            "\nib_batch_worker_exit() {", 1
        )[0]
        program = "ib_batch_compose_down() {\n" + cleanup + r"""
run_compose() { return 124; }
build_routine() {
    ib_batch_active_base=base
    ib_batch_active_project=build_fixture
    if [[ "$1" == error.conf ]]; then ib_batch_finish_compose 23
    else ib_batch_finish_compose 0
    fi
}
profiles=(warn.conf)
run_build_all 0
"""
        warn, logs = self.run_queue(program, 8)
        self.assertEqual(warn.returncode, 2, warn.stdout + warn.stderr)
        self.assertIn("Profiles: 1 | Succeeded: 1 | Failed: 0", warn.stdout)
        self.assertRegex(warn.stdout, r"\[WARN\] +\d\d:\d\d:\d\d  warn .*124")
        self.assertIn("phase=post status=124", logs["warn"])
        mixed, logs = self.run_queue(program.replace("(warn.conf)", "(warn.conf error.conf)"), 8)
        self.assertEqual(mixed.returncode, 1, mixed.stdout + mixed.stderr)
        self.assertIn("Profiles: 2 | Succeeded: 1 | Failed: 1", mixed.stdout)
        self.assertRegex(mixed.stdout, r"\[FAIL\] +\d\d:\d\d:\d\d  error .*23")

    @unittest.skipUnless(shutil.which("flock"), "requires flock")
    def test_windows_podman_project_cleanup_is_serial_and_keeps_failures(self):
        launcher = SCRIPT.read_text(encoding="utf-8")
        cleanup = launcher.split("\nib_batch_compose_down() {\n", 1)[1].split(
            "\nib_batch_finish_compose() {", 1
        )[0]
        program = "ib_batch_compose_down() {\n" + cleanup + r"""
CONTAINER_RUNTIME=podman
DOCKER_WINDOWS_BRIDGE=1
COMPOSE_CMD=(podman.exe compose)
WINDOWS_PODMAN_QUEUE_PROVIDER=1
ROUTERFW_JOBS=3
ib_batch_windows_podman_down() {
    if ! mkdir cleanup-in-progress; then
        printf 'overlap\n'
        return 99
    fi
    sleep 0.1
    rmdir cleanup-in-progress || return 96
    [[ "$1" != build_b ]]
}
build_routine() { ib_batch_compose_down base "build_${1%.conf}" pre; }
profiles=(a.conf b.conf c.conf)
run_build_all 0
"""
        result, logs = self.run_queue(program, 8)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Profiles: 3 | Succeeded: 2 | Failed: 1", result.stdout)
        self.assertNotIn("overlap", "".join(logs.values()))
        self.assertIn("phase=pre status=1", logs["b"])

    def test_windows_podman_removes_only_labels_and_does_not_force_network_removal(self):
        launcher = SCRIPT.read_text(encoding="utf-8")
        cleanup = launcher.split("\nib_batch_windows_podman_down() {\n", 1)[1].split(
            "\nib_batch_compose_down() {", 1
        )[0]
        program = "ib_batch_windows_podman_down() {\n" + cleanup + r"""
timeout() {
    shift 3
    printf '%s\n' "$*" >&2
    case "$1 $2" in
      'podman.exe ps')
        if [[ "$MODE" == error ]]; then return 42; fi
        printf '%s\r\n' 111122223333aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
        ;;
      'podman.exe network')
        if [[ "$3" == ls ]]; then
            if [[ "$MODE" == bad ]]; then printf '%s\n' --force; else printf '%s\r\n' abcdef123456; fi
        fi
        ;;
    esac
}
CONTAINER_CMD=(podman.exe)
ib_batch_windows_podman_down build_case
"""
        for mode, code in (("normal", 0), ("bad", 2), ("error", 42)):
            with self.subTest(mode=mode):
                result = subprocess.run(
                    ["bash", "-c", program], env=dict(os.environ, MODE=mode),
                    text=True, capture_output=True, timeout=5,
                )
                self.assertEqual(result.returncode, code, result.stderr)
                calls = result.stderr.splitlines()
                self.assertIn("--filter label=io.podman.compose.project=build_case", calls[0])
                if mode == "normal":
                    self.assertIn("--filter label=io.podman.compose.project=build_case", calls[1])
                    self.assertTrue(calls[2].startswith("podman.exe rm --force --ignore 111122223333"))
                    self.assertEqual(calls[3], "podman.exe network rm --ignore abcdef123456")
                else:
                    self.assertNotIn("podman.exe rm", result.stderr)
                    self.assertNotIn("podman.exe network rm", result.stderr)

    def test_prepares_each_image_type_once_before_any_worker(self):
        program = r'''
mkdir profiles system
printf '%s\n' https://example.invalid/24.10/ib > profiles/one.conf
cp profiles/one.conf profiles/two.conf
printf '%s\n' https://example.invalid/19.07/ib > profiles/three.conf
printf 'modern\n' > system/dockerfile
printf 'legacy\n' > system/dockerfile.legacy
printf 'ssl\n' > system/openssl.cnf
source_profile_value() { cat "$2"; }
cat > engine <<'ENGINE'
#!/bin/bash
[[ "$1" == build ]] || exit 1
printf '%s\n' "$*" >> engine-builds
ENGINE
chmod +x engine
CONTAINER_RUNTIME=podman
CONTAINER_CMD=(./engine)
profiles=(one.conf two.conf three.conf)
build_routine() {
    [[ $(wc -l < engine-builds) == 2 && -f "$batch_compose_override" ]] || return 51
    grep -q '^  builder-openwrt:' "$batch_compose_override" &&
        grep -q '^  builder-oldwrt:' "$batch_compose_override"
}
run_build_all 0
'''
        result, logs = self.run_queue(program, 10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.count("[BUILD]"), 2)
        self.assertIn("[BUILD] builder-openwrt | prepare-modern.txt", result.stdout)
        self.assertIn("[BUILD] builder-oldwrt | prepare-legacy.txt", result.stdout)
        self.assertRegex(result.stdout, r"Logs: firmware_output/\.build_logs/\d{8}-\d{6}-sh-")
        self.assertEqual(len(logs), 3)

    def test_failed_image_preparation_blocks_only_its_variant(self):
        program = r'''
mkdir profiles system
printf '%s\n' https://example.invalid/24.10/ib > profiles/modern.conf
printf '%s\n' https://example.invalid/19.07/ib > profiles/legacy.conf
printf 'legacy\n' > system/dockerfile.legacy
printf 'modern\n' > system/dockerfile
printf 'ssl\n' > system/openssl.cnf
source_profile_value() { cat "$2"; }
cat > engine <<'ENGINE'
#!/bin/bash
if [[ "$1" == image && "$3" == localhost/routerfw-ib-modern:* ]]; then exit 0; fi
[[ "$1" == build ]] || exit 1
echo 'controlled image preparation failure'
exit 37
ENGINE
chmod +x engine
CONTAINER_RUNTIME=podman
CONTAINER_CMD=(./engine)
profiles=(modern.conf legacy.conf)
build_routine() { printf 'WORKER %s\n' "$1"; }
run_build_all 0
'''
        result, logs = self.run_queue(program, 10)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("IB_IMAGE_PREPARE_FAILED (37)", result.stderr)
        self.assertIn("WORKER modern.conf", logs["modern"])
        self.assertIn("IB_IMAGE_PREPARE_FAILED (37)", logs["legacy"])
        self.assertIn("prepare-legacy.txt", logs["legacy"])
        self.assertNotIn("WORKER", logs["legacy"])

    def test_windows_podman_batch_refuses_docker_compose_fallback(self):
        result, logs = self.run_queue(
            "profiles=(one.conf two.conf)\n"
            "CONTAINER_RUNTIME=podman\nDOCKER_WINDOWS_BRIDGE=1\n"
            "COMPOSE_CMD=(podman.exe compose)\n"
            "build_routine() { printf 'UNSAFE WORKER STARTED\\n'; }\nrun_build_all 0", 8,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("podman-compose.exe", result.stderr)
        self.assertNotIn("UNSAFE WORKER STARTED", result.stdout)
        self.assertEqual(logs, {})

    def run_queue(self, program, timeout_seconds, *, verbose=False, tty_size=None, terminal_input=b""):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Extract the real scheduler function and its process-group helpers.
            source = SCRIPT.read_text(encoding="utf-8-sig")
            cleanup = source.split("\ncleanup_interrupt() {\n", 1)[1].split("\ntrap cleanup_runtime", 1)[0]
            supervisor = source.split("\nbatch_worker_group() {\n", 1)[1].split("\n# --- Checksum", 1)[0]
            script = root / "supervisor.sh"
            script.write_text(
                "cleanup_runtime() { :; }\nprint_menu_frame() { printf 'FRAME %s\\n' \"$1\"; }\ncleanup_interrupt() {\n" + cleanup +
                "\ntrap cleanup_interrupt TERM INT\nbatch_worker_group() {\n" + supervisor + "\n" + program,
                encoding="utf-8",
            )
            env = {
                # TestGate включает TEST_MODE для CLI-проб, но здесь движок подменён
                # локальной фикстурой, а подготовка образов должна пройти штатную ветку.
                **{key: value for key, value in os.environ.items()
                   if not key.startswith(('L_BUILD_', 'ROUTERFW_TEST_'))},
                "SYS_LANG": "EN", "BUILD_MODE": "IMAGE", "ROUTERFW_JOBS": "1", "ROUTERFW_QUEUE_VERBOSE": str(int(verbose)),
                "ROUTERFW_IB_TIMEOUT_SECONDS": str(timeout_seconds),
                "L_IB_BATCH_INVALID_TIMEOUT": "invalid timeout",
                "L_IB_BATCH_TIMED_OUT": "timed out",
                "L_QUEUE_ACTIVE": "Building", "L_QUEUE_PENDING": "Waiting to start",
                "L_BUILD_SUMMARY_PROFILES": "Profiles", "L_BUILD_SUMMARY_OK": "Succeeded",
                "L_BUILD_SUMMARY_FAIL": "Failed", "L_BUILD_SUMMARY_EXIT": "Exit code",
            }
            if tty_size:
                result = self.capture_tty(script, root, env, tty_size, terminal_input)
            else:
                result = subprocess.run(
                    ["bash", str(script)], cwd=root, input="", text=True, capture_output=True, timeout=16, env=env,
                )
            paths = list(root.glob("firmware_output/.build_logs/*/*.log"))
            logs = {p.stem: p.read_text(encoding="utf-8") for p in paths}
            return result, logs

    def capture_tty(self, script, root, env, size, terminal_input=b""):
        import errno
        import fcntl
        import pty
        import select
        import struct
        import termios
        import time

        master, slave = pty.openpty()
        args = ["bash", str(script)]
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
            child = subprocess.Popen(args, cwd=root, stdin=slave, stdout=slave, stderr=slave,
                                     env=env | {"TERM": "xterm", "NO_COLOR": ""})
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        if terminal_input:
            os.write(master, terminal_input)
        buffer = bytearray()
        deadline = time.monotonic() + 16
        try:
            while time.monotonic() < deadline:
                if not select.select([master], [], [], 0.1)[0]:
                    continue
                try:
                    chunk = os.read(master, 8192)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not chunk:
                    break
                buffer.extend(chunk)
            status = child.wait(timeout=1)
        finally:
            os.close(master)
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)
        return subprocess.CompletedProcess(args, status, buffer.decode().replace("\r\n", "\n"), "")

    def test_live_panel_shows_both_lists_and_preserves_completion_history(self):
        for size in ((30, 95), (4, 35)):
            with self.subTest(size=size):
                result, _ = self.run_queue(
                    "profiles=(one.conf two.conf three.conf)\n"
                    "build_routine() { sleep 0.55; }\nrun_build_all 0", 8, tty_size=size,
                )
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("  Building (1)\n    one\n  Waiting to start (2)\n    two, three\n", result.stdout)
                self.assertIn("  Building (1)\n    two\n  Waiting to start (1)\n    three\n", result.stdout)
                self.assertRegex(result.stdout, r'Log index: profiles\.tsv\n  [─-]{20,56}\n')
                self.assertRegex(result.stdout, r'\n  [─-]{20,56}\n  Building')
                cleanup = r"\x1b\[6A\r\x1b\[0J"
                if size[0] > 4:
                    self.assertRegex(result.stdout, cleanup)
                else:
                    self.assertNotRegex(result.stdout, cleanup)
                self.assertNotIn("[RUN]", result.stdout)
                for name in ("one", "two", "three"):
                    self.assertEqual(len(re.findall(rf"\[OK\] +\d\d:\d\d:\d\d  {name}\n", result.stdout)), 1)

    def test_queue_panel_never_scrolls_into_completion_history(self):
        names = [f"stub_{i:02}" for i in range(1, 7)]
        height, width = 10, 95
        result, _ = self.run_queue(
            f"profiles=({' '.join(name + '.conf' for name in names)})\n"
            "build_routine() { sleep 0.3; }\nrun_build_all 0", 8, tty_size=(height, width),
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Building (1)", result.stdout)
        # Reconstruct the visible terminal and scrollback, not just its raw byte stream.
        screen, history = [""] * height, []
        y = x = 0

        def next_line():
            nonlocal y, x
            if y == height - 1:
                history.append(screen.pop(0))
                screen.append("")
            else:
                y += 1
            x = 0

        for token in re.findall(r"\x1b\[[\d;]*[A-Za-z]|.", result.stdout, re.S):
            if token == "\n":
                next_line()
            elif token == "\r":
                x = 0
            elif token.startswith("\x1b["):
                if token.endswith("A"):
                    y = max(0, y - int(token[2:-1]))
                elif token == "\x1b[0J":
                    screen[y] = screen[y][:x]
                    screen[y+1:] = [""] * (height-y-1)
            else:
                if x == width:
                    next_line()
                line = screen[y].ljust(x)
                screen[y] = line[:x] + token + line[x+1:]
                x += 1
        rendered = "\n".join(history + screen)
        self.assertNotIn("Building (", rendered)
        self.assertNotIn("Waiting to start (", rendered)
        for name in names:
            self.assertRegex(rendered, rf"\[OK\] +\d\d:\d\d:\d\d  {name}\n")
        self.assertRegex(rendered, r"\[6/6\] \[OK\] +\d\d:\d\d:\d\d  stub_06\n+=== Parallel build summary")

    def test_interactive_jobs_prompt_uses_selection_before_launch_and_can_cancel(self):
        program = (
            "profiles=(one.conf two.conf three.conf)\n"
            "build_routine() { printf 'starting %s\\n' \"$1\"; sleep 0.6; }\n"
            "run_build_all 1"
        )
        result, logs = self.run_queue(program, 8, tty_size=(30, 95), terminal_input=b"bad\n-4\n1.5\n2\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("FRAME Parallel build | Image Builder", result.stdout)
        self.assertIn("Simultaneous builds (0 = back) [1]:", result.stdout)
        self.assertEqual(result.stdout.count("Enter a positive whole number, or 0 to go back."), 3)
        self.assertIn("Parallel build limit: 2", result.stdout)
        self.assertIn("Building (2)", result.stdout)
        self.assertCountEqual(logs, ("one", "two", "three"))
        huge = b"18446744073709551618"
        result, logs = self.run_queue(program, 8, tty_size=(30, 95), terminal_input=huge + b"\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Parallel build limit: " + huge.decode(), result.stdout)
        self.assertIn("Building (3)", result.stdout)
        self.assertCountEqual(logs, ("one", "two", "three"))
        result, logs = self.run_queue(program, 8, tty_size=(30, 95), terminal_input=b"0\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertFalse(logs)
        self.assertNotIn("profiles.tsv", result.stdout)
        result, logs = self.run_queue(program, 8, tty_size=(30, 95), terminal_input=b"\n\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("Parallel build limit: 1", result.stdout)
        self.assertCountEqual(logs, ("one", "two", "three"))

    def test_hung_worker_and_its_process_group_stop_and_refill_slot(self):
        result, logs = self.run_queue(r'''
profiles=(stalled.conf next.conf)
build_routine() {
    [[ "$ROUTERFW_BATCH_IB" == 1 ]] || return 99
    if IFS= read -r line; then return 99; fi
    if [[ "$1" == stalled.conf ]]; then
        trap 'printf "%s\n" worker-term; exit 143' TERM
        bash -c 'trap "echo descendant-term; exit 0" TERM; while :; do sleep 0.1; done' &
        wait "$!"
    else
        printf '%s\n' next-build
    fi
}
run_build_all 0
''', 1)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertRegex(result.stdout.split("=== Parallel build summary ===", 1)[0], r"\[1/2\] \[TIMEOUT\] +\d\d:\d\d:\d\d  stalled")
        self.assertRegex(result.stdout, r"\[TIMEOUT\] +\d\d:\d\d:\d\d  stalled \| Exit code: 124\n +stalled\.log")
        self.assertIn("Profiles: 2 | Succeeded: 1 | Failed: 1", result.stdout)
        self.assertIn("worker-term", logs["stalled"])
        self.assertIn("descendant-term", logs["stalled"])
        self.assertIn("next-build", logs["next"])

    def test_queue_prints_complete_lists_on_state_changes_and_names_logs(self):
        result, logs = self.run_queue(r'''
profiles=(first.conf pending_profile_with_a_very_long_identifier_1.conf pending_profile_with_a_very_long_identifier_2.conf)
build_routine() {
    printf '%s\n' "$1"
    if [[ "$1" == first.conf ]]; then sleep 0.7; return 7; fi
    return 0
}
run_build_all 0
''', 8, verbose=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        first = "pending_profile_with_a_very_long_identifier_1"
        second = "pending_profile_with_a_very_long_identifier_2"
        rows = re.findall(r"^  (?:Building|Waiting to start) \(.*\)$", result.stdout, re.M)
        self.assertEqual(rows, [
            "  Building (1)", "  Waiting to start (2)",
            "  Building (1)", "  Waiting to start (1)",
            "  Building (1)", "  Waiting to start (0)",
            "  Building (0)", "  Waiting to start (0)",
        ])
        self.assertIn(f"  Waiting to start (2)\n    {first}\n    {second}\n", result.stdout)
        self.assertIn(f"  Building (1)\n    {first}\n", result.stdout)
        self.assertIn(f"  Building (1)\n    {second}\n", result.stdout)
        summary = result.stdout.split("=== Parallel build summary ===", 1)[1]
        self.assertIn("Profiles: 3 | Succeeded: 2 | Failed: 1", summary)
        self.assertRegex(summary, r"Elapsed: \d\d:\d\d:\d\d")
        self.assertRegex(summary, r"\[FAIL\] +\d\d:\d\d:\d\d  first \| Exit code: 7\n +first\.log")
        for profile in (first, second):
            self.assertRegex(result.stdout.split("=== Parallel build summary ===", 1)[0], rf"\[OK\] +\d\d:\d\d:\d\d  {profile}")
            self.assertNotIn(f"[OK] {profile}", summary)
        self.assertEqual(set(logs), {"first", first, second})
        self.assertRegex(result.stdout, r"\.build_logs/[0-9]{8}-[0-9]{6}-sh-[A-Za-z0-9]{8}/first\.log")

    def test_interactive_queue_builds_every_discovered_profile_exactly_once(self):
        self.assert_discovered_queue([f"fixture_{i}" for i in range(1, 8)], verbose=True)
        self.assert_discovered_queue([f"fixture_{i:02}" for i in range(1, 23)])

    def test_interactive_queue_summary_uses_menu_language_with_old_catalog(self):
        for lang, title, counts, exit_label in (
            ("RU", "Итоги параллельной сборки", "Профили: 2 | Успешно: 1 | Ошибки: 1", "Код выхода"),
            ("FA", "خلاصهٔ ساخت موازی", "پروفایل‌ها: 2 | موفق: 1 | ناموفق: 1", "کد خروج"),
            ("ZH", "并行构建汇总", "配置: 2 | 成功: 1 | 失败: 1", "退出代码"),
        ):
            with self.subTest(lang=lang):
                self.assert_discovered_queue(["fixture_bad", "fixture_ok"], lang=lang,
                                             old_labels=True, expected=(title, counts, exit_label))

    def assert_discovered_queue(self, names, *, lang="EN", old_labels=False, expected=None, verbose=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("_Builder.sh", "system/version.env", "system/lang/en.env",
                             "system/lang/cli.en.env"):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            if lang != "EN":
                for prefix in ("", "cli."):
                    relative = f"system/lang/{prefix}{lang.lower()}.env"
                    original = (ROOT / relative).read_bytes()
                    if old_labels and not prefix:
                        original = b"".join(line for line in original.splitlines(keepends=True)
                                            if not line.startswith(b"L_BUILD_SUMMARY_"))
                    (root / relative).write_bytes(original)
            profiles = root / "profiles"
            profiles.mkdir()
            for name in reversed(names):
                (profiles / f"{name}.conf").write_text(
                    'IMAGEBUILDER_URL="https://example.invalid/fixture.tar.zst"\n'
                    'SRC_ARCH="aarch64_generic"\n',
                    encoding="utf-8",
                )
            compose_log = root / "compose.log"
            runtime = root / "docker"
            runtime.write_text(r"""#!/bin/sh
project=
while [ "$#" -gt 0 ]; do
    case "$1" in
        -p) project="$2"; shift ;;
        up)
            printf '%s\n' "$project" >> compose.log
            [ "$project" != build_fixture_bad ] || exit 7
            exit 0 ;;
    esac
    shift
done
""", encoding="utf-8")
            runtime.chmod(0o700)
            env = {
                **os.environ,
                "ROUTERFW_TEST_MODE": "1", "ROUTERFW_RUNTIME": "docker",
                "ROUTERFW_NO_CLS": "1", "NO_COLOR": "1", "ROUTERFW_JOBS": "6", "ROUTERFW_QUEUE_VERBOSE": str(int(verbose)),
                "PATH": str(root) + os.pathsep + os.environ["PATH"],
            }
            for key in ("ROUTERFW_TEST_BUILD_STATUS", "ROUTERFW_TEST_COMPOSE_BASE",
                        "ROUTERFW_TEST_COMPOSE_LOG"):
                env.pop(key, None)
            result = subprocess.run(
                ["bash", "./_Builder.sh", f"--lang={lang}"], cwd=root,
                input="A\n\n0\n\n", text=True, capture_output=True, timeout=16, env=env,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            logs = list(root.glob("firmware_output/.build_logs/*/*.log"))
            self.assertCountEqual([p.name for p in logs], [f"{name}.log" for name in names], output)
            if expected:
                title, counts, exit_label = expected
                live, summary = output.split(f"=== {title} ===", 1)
                self.assertIn(counts, summary)
                self.assertRegex(summary, rf"\[FAIL\] +\d\d:\d\d:\d\d  fixture_bad \| {exit_label}: 7\n +fixture_bad\.log")
                self.assertRegex(live, r"\[OK\] +\d\d:\d\d:\d\d  fixture_ok")
                self.assertNotIn("Parallel build summary", output)
                return
            self.assertNotIn("[FAIL]", output)
            self.assertIn("=== Parallel build summary ===", output)
            self.assertIn(f"Profiles: {len(names)} | Succeeded: {len(names)} | Failed: 0", output)
            # The existing main menu still uses its own palette. Verify the new
            # result rows and summary, not the unrelated screen after returning.
            summary = output.split("=== Parallel build summary ===", 1)[1]
            live = output.split("=== Parallel build summary ===", 1)[0]
            self.assertNotIn("[OK]", summary)
            detail_rows = [line for line in live.splitlines() if "[OK]" in line and "fixture_" in line]
            self.assertEqual(len(detail_rows), len(names), output)
            self.assertIn(f"[{len(names)}/{len(names)}] [OK]", detail_rows[-1])
            self.assertTrue(all("\\x1b[" not in line for line in detail_rows))
            index, = root.glob("firmware_output/.build_logs/*/profiles.tsv")
            self.assertEqual(index.read_text().splitlines(), ["profile\tlog"] + [
                f"{name}\t{index.parent / (name + '.log')}" for name in sorted(names)
            ])
            self.assertIn("  Building (6)\n", live)
            self.assertIn(f"  Waiting to start ({len(names)-6})\n", live)
            for name in names:
                self.assertRegex(live, rf"(?m)^    [^\n]*\b{name}\b")
            if verbose:
                self.assertIn("[RUN]", live)
            else:
                self.assertNotIn("[RUN]", live)
                self.assertNotIn("[ROUTERFW_IB_BATCH]", live)
                self.assertIn("[ROUTERFW_IB_BATCH]", (index.parent / "run-info.txt").read_text())
            starts = compose_log.read_text().splitlines()
            self.assertCountEqual(starts, [f"build_{name}" for name in names])

    def test_invalid_deadline_fails_before_launch(self):
        result, logs = self.run_queue("profiles=(no.conf)\nbuild_routine() { echo unexpected; }\nrun_build_all 0", "0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid timeout", result.stderr)
        self.assertFalse(logs)
