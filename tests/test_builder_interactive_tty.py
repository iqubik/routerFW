#!/usr/bin/env python3
# file: tests/test_builder_interactive_tty.py
"""Regressions for Menuconfig TTY handling and successful SB -> IB profile handoff.

No Docker, Podman or user profile is used; shell helpers are extracted verbatim
from _Builder.sh and executed with mocked external effects.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
import temp_support
SHELL = (ROOT / "_Builder.sh").read_text(encoding="utf-8")


def function(name: str) -> str:
    # A nested function is present inside run_menuconfig's generated heredoc.
    # Its closing brace is not the end of the host function; require a blank
    # line after the closing brace to find the actual function boundary.
    match = re.search(rf"(?ms)^{re.escape(name)}\(\) \{{\n.*?^\}}\n(?=\n|\Z)", SHELL)
    if match is None:
        raise AssertionError(f"Missing Bash function: {name}")
    return match.group(0)


HELPERS = "\n".join(function(name) for name in (
    "write_compose_env_file", "compose_files_for", "run_compose", "run_compose_interactive"
))


@unittest.skipUnless(sys.platform.startswith("linux"), "POSIX pseudo-terminal required")
class MenuconfigTty(unittest.TestCase):
    def test_compose_files_do_not_use_empty_interpolation_defaults(self):
        for name in ("docker-compose.yaml", "docker-compose-src.yaml"):
            with self.subTest(name=name):
                source = (ROOT / "system" / name).read_text(encoding="utf-8-sig")
                # podman-compose 1.0.x leaves these expressions unexpanded.
                self.assertNotRegex(source, r"\$\{\w+:?-\}")
                self.assertEqual(source.count("      - ROUTERFW_BUILD_RUN_ID\n"), 2)
                self.assertIn("${ROUTERFW_BIND_RO_SUFFIX:-:ro}", source)
                self.assertIn("${ROUTERFW_BIND_RW_SUFFIX:-:rw}", source)

    def test_only_unsupported_podman_project_down_drops_remove_orphans(self):
        prefix = (
            HELPERS + '\n'
            + 'COMPOSE_CMD=(printf "%s\\n")\n'
            + 'run_compose system/docker-compose.yaml -p build_fixture '
        )
        cases = (
            ("podman", "0", "down --remove-orphans", ["-p", "build_fixture", "down"]),
            ("podman", "1", "down --remove-orphans", ["-p", "build_fixture", "down", "--remove-orphans"]),
            ("docker", "0", "down --remove-orphans", ["-p", "build_fixture", "down", "--remove-orphans"]),
            ("podman", "0", "up --remove-orphans --exit-code-from svc svc",
             ["-p", "build_fixture", "up", "--remove-orphans", "--exit-code-from", "svc", "svc"]),
        )
        for runtime, supported, command, suffix in cases:
            with self.subTest(runtime=runtime, supported=supported, command=command):
                result = subprocess.run(
                    ["bash", "-c", prefix + command], capture_output=True, text=True, timeout=5,
                    env={**os.environ, "CONTAINER_RUNTIME": runtime, "COMPOSE_DOWN_REMOVE_ORPHANS": supported,
                         "ROUTERFW_TEST_COMPOSE_LOG": "", "DOCKER_WINDOWS_BRIDGE": "0"},
                    check=True,
                )
                args = ["-f", "system/docker-compose.yaml"]
                if runtime == "podman":
                    args += ["-f", "system/podman-compose.yaml"]
                self.assertEqual(result.stdout.splitlines(), args + suffix)

    def test_menu_clear_is_terminal_only_and_preserves_scrollback(self):
        import pty

        code = function("clear_menu_screen") + '\nclear_menu_screen\nprintf "NEXT"\n'
        base = dict(os.environ, TERM="xterm-256color")
        for key in ("CLI_CMD", "ROUTERFW_NO_CLS", "WT_SESSION", "WSL_INTEROP", "WSL_DISTRO_NAME", "DOCKER_WINDOWS_BRIDGE"):
            base.pop(key, None)
        erase = subprocess.check_output(["clear", "-x"], env=base)
        self.assertNotIn(b"\x1b[3J", erase)
        full_erase = subprocess.check_output(["clear"], env=base)
        cases = (
            ({}, erase), ({"ROUTERFW_NO_CLS": "1"}, b""), ({"CLI_CMD": "EDIT"}, b""),
            ({"TERM": "dumb"}, b""), ({"TERM": "dumb", "WT_SESSION": "fixture"}, full_erase),
            ({"TERM": "", "WSL_INTEROP": "/run/WSL/fixture"}, full_erase),
            ({"WSL_INTEROP": "/run/WSL/fixture"}, full_erase),
            ({"WSL_DISTRO_NAME": "Debian"}, full_erase),
            ({"DOCKER_WINDOWS_BRIDGE": "1"}, full_erase),
            ({"TERM": "routerfw-no-terminfo"}, b"\x1b[H\x1b[2J\x1b[H"),
        )
        for overrides, expected in cases:
            with self.subTest(overrides=overrides):
                master, slave = pty.openpty()
                try:
                    result = subprocess.run(["bash", "-c", code], env={**base, **overrides},
                                            stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                                            timeout=5)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    os.set_blocking(master, False)
                    parts = []
                    while True:
                        try:
                            part = os.read(master, 4096)
                        except BlockingIOError:
                            break
                        if not part:
                            break
                        parts.append(part)
                    self.assertEqual(b"".join(parts), expected + b"NEXT")
                finally:
                    os.close(slave)
                    os.close(master)
        # Вход в T очищает терминал вывода даже при вводе меню из pipe.
        master, slave = pty.openpty()
        try:
            output_only = code.replace("\nclear_menu_screen\n", "\nclear_menu_screen output-tty\n")
            child = subprocess.run(["bash", "-c", output_only], env=base,
                                   input=b"", stdout=slave, stderr=subprocess.PIPE,
                                   timeout=5, check=True)
            self.assertEqual(child.stderr, b"")
            os.set_blocking(master, False)
            self.assertEqual(os.read(master, 4096), erase + b"NEXT")
        finally:
            os.close(slave)
            os.close(master)
        result = subprocess.run(["bash", "-c", code], env=base, input=b"",
                                capture_output=True, timeout=5, check=True)
        self.assertEqual(result.stdout, b"NEXT")

    def test_main_menu_clears_full_viewport_after_startup_and_mode_switch(self):
        import errno
        import pty
        import shutil

        with tempfile.TemporaryDirectory(prefix="routerfw-screen-") as directory:
            root = Path(directory)
            shutil.copyfile(ROOT / "_Builder.sh", root / "_Builder.sh")
            shutil.copytree(ROOT / "system/lang", root / "system/lang")
            shutil.copyfile(ROOT / "system/version.env", root / "system/version.env")
            (root / "profiles").mkdir()
            (root / "profiles/test.conf").write_text(
                "IMAGEBUILDER_URL=fixture\nSRC_BRANCH=fixture\n", encoding="ascii",
            )
            master, slave = pty.openpty()
            env = dict(os.environ, ROUTERFW_TEST_MODE="1", TERM="xterm-256color",
                       WT_SESSION="fixture")
            env.pop("ROUTERFW_NO_CLS", None)
            # Even with a pipe for menu input, redraw the real output terminal.
            child = subprocess.Popen(
                ["bash", "./_Builder.sh"], cwd=root, env=env,
                stdin=subprocess.PIPE, stdout=slave, stderr=slave,
            )
            os.close(slave)
            try:
                child.stdin.write(b"M\n0\nY\nx")
                child.stdin.close()
                from select import select
                from time import monotonic
                deadline = monotonic() + 12
                chunks = []
                while monotonic() < deadline and select([master], [], [], max(0, deadline - monotonic()))[0]:
                    try:
                        chunk = os.read(master, 16384)
                    except OSError as error:
                        if error.errno == errno.EIO:
                            break
                        raise
                    if not chunk:
                        break
                    chunks.append(chunk)
                self.assertEqual(child.wait(timeout=2), 0)
                data = b"".join(chunks)
                erase = subprocess.check_output(["clear"], env=env)
                self.assertEqual(data.count(erase), 2, data[-1500:])
                renderings = data.split(erase)
                self.assertIn(b"[INIT]", renderings[0])
                for rendered in renderings[1:]:
                    self.assertIn(b"OpenWrt FW Linux Builder", rendered)
            finally:
                if child.poll() is None:
                    child.kill()
                child.wait()
                os.close(master)

    def test_wsl_docker_bridge_forces_compose_ansi_when_output_is_piped(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-compose-ansi-") as td:
            root = Path(td)
            args_file = root / "args"
            fake = root / "compose-mock"
            fake.write_text(
                "#!/bin/bash\nprintf '%s\\n' \"$@\" > \"$COMPOSE_ARGS_LOG\"\n",
                encoding="utf-8",
            )
            fake.chmod(0o755)
            code = (HELPERS + "\n"
                    + 'write_compose_env_file() { :; }\n'
                    + 'CONTAINER_RUNTIME=docker\nDOCKER_WINDOWS_BRIDGE=1\n'
                    + 'COMPOSE_LABEL="docker.exe compose"\n'
                    + f'COMPOSE_CMD=("{fake}")\n'
                    + 'run_compose system/docker-compose-src.yaml version\n')
            result = subprocess.run(
                ["bash", "-c", code], capture_output=True, text=True, cwd=root,
                env={**os.environ, "COMPOSE_ARGS_LOG": str(args_file)},
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("--ansi\nalways\n", args_file.read_text(encoding="utf-8"))

    def test_wsl_bridge_interactive_compose_inherits_terminal_on_both_streams(self):
        import pty
        import select
        import time

        with tempfile.TemporaryDirectory(prefix="routerfw-tty-") as td:
            fake = Path(td) / "compose-mock"
            fake.write_text(
                "#!/bin/bash\n"
                "[ -t 0 ] && [ -t 1 ] || { echo 'NOT_A_TTY'; exit 71; }\n"
                "printf 'TTY_OK\\n'\n", encoding="utf-8"
            )
            fake.chmod(0o755)
            body = (HELPERS + "\n"
                    + "CONTAINER_RUNTIME=docker\nDOCKER_WINDOWS_BRIDGE=1\n"
                    + f'COMPOSE_CMD=("{fake}")\n'
                    + 'run_compose_interactive system/docker-compose-src.yaml -p sample run --rm -it service /bin/bash\n')
            sh = Path(td) / "invoke.sh"
            sh.write_text(body, encoding="utf-8")
            # Both routes must work: direct terminal descriptors and redirected
            # stdio *with* an existing controlling terminal (/dev/tty).
            for redirected_stdio in (False, True):
                with self.subTest(redirected_stdio=redirected_stdio):
                    pid, fd = pty.fork()
                    if pid == 0:
                        os.chdir(td)
                        if redirected_stdio:
                            # Child inherits the controlling TTY but its stdio
                            # is piped: run_compose_interactive must reattach.
                            result = subprocess.run(
                                ["/bin/bash", str(sh)], input="", text=True,
                                capture_output=True,
                            )
                            os._exit(result.returncode)
                        os.execl("/bin/bash", "bash", str(sh))
                    chunks = []
                    deadline = time.monotonic() + 7
                    status = None
                    while time.monotonic() < deadline:
                        ready, _, _ = select.select([fd], [], [], 0.2)
                        if ready:
                            try:
                                data = os.read(fd, 8192)
                            except OSError:
                                data = b""
                            if data:
                                chunks.append(data)
                        done, child_status = os.waitpid(pid, os.WNOHANG)
                        if done:
                            status = child_status
                            break
                    if status is None:
                        os.kill(pid, 9)
                        os.waitpid(pid, 0)
                        os.close(fd)
                        self.fail("Interactive Compose mock hung")
                    while True:
                        try:
                            remaining = os.read(fd, 8192)
                            if not remaining:
                                break
                            chunks.append(remaining)
                        except OSError:
                            break
                    os.close(fd)
                    output = b"".join(chunks).decode("utf-8", "replace")
                    self.assertEqual(os.waitstatus_to_exitcode(status), 0, output)
                    self.assertIn("TTY_OK", output)
                    self.assertNotIn("NOT_A_TTY", output)

    def test_interactive_compose_refuses_headless_stdin(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-headless-") as td:
            catalog = (ROOT / "system/lang/en.env").read_text(encoding="utf-8")
            required = re.search(r"(?m)^L_TERM_REQUIRED=(.+)$", catalog).group(1)
            code = (HELPERS + "\n"
                    + f"L_TERM_REQUIRED={shlex.quote(required)}\n"
                    + 'CONTAINER_RUNTIME=docker\nDOCKER_WINDOWS_BRIDGE=0\n'
                    + 'COMPOSE_CMD=(/bin/true)\n'
                    + 'run_compose_interactive system/docker-compose-src.yaml -p sample run --rm -it service /bin/bash\n')
            # Redirected stdin alone does not mean headless: WSL may retain
            # /dev/tty even with captured stdio. A new session guarantees this
            # test has no controlling terminal on Linux/WSL.
            result = subprocess.run(
                ["bash", "-c", code], input="", text=True,
                capture_output=True, cwd=td, start_new_session=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires a terminal", result.stderr)

    def test_menuconfig_failure_does_not_process_old_manual_config(self):
        with tempfile.TemporaryDirectory(prefix="routerfw-mc-fail-") as td:
            root = Path(td)
            (root / "profiles").mkdir()
            profile = root / "profiles" / "sample.conf"
            original = 'SRC_BRANCH="openwrt-25.12"\n'
            profile.write_text(original, encoding="utf-8")
            out = root / "firmware_output" / "sourcebuilder" / "sample"
            out.mkdir(parents=True)
            manual = out / "manual_config"
            manual.write_text("STALE_MENUCONFIG\n", encoding="utf-8")
            code = (function("run_menuconfig") + "\n"
                    + 'C_LBL= C_RST= C_KEY= C_VAL= L_K_LAUNCH=\n'
                    + 'run_compose_interactive() { return 77; }\n'
                    + 'run_menuconfig sample.conf\n')
            result = subprocess.run(["bash", "-c", code], input="", text=True, capture_output=True, cwd=td)
            self.assertEqual(result.returncode, 77, result.stdout + result.stderr)
            self.assertEqual(profile.read_text(encoding="utf-8"), original)
            self.assertEqual(manual.read_text(encoding="utf-8"), "STALE_MENUCONFIG\n")
            self.assertFalse((out / "_menuconfig_runner.sh").exists())


@unittest.skipUnless(sys.platform.startswith("linux"), "POSIX Bash required")
class SourceImagebuilderProfile(unittest.TestCase):
    def test_successful_sb_discovery_updates_active_profile_only_with_user_consent(self):
        """Simulate a successful SB build; verify its actual Bash profile-write path."""
        builder = ("\n".join(function(n) for n in (
            "source_profile_value", "source_output_snapshot", "source_output_new_dir",
            "source_output_ib_enabled", "source_output_ib_archive", "run_single_build_compose",
            "create_perms_script", "ensure_profile_dirs", "build_routine",
        )))
        for ib in (True, False):
            with self.subTest(ib=ib), tempfile.TemporaryDirectory(prefix="routerfw-ib-handoff-") as td:
                root = Path(td)
                (root / "profiles").mkdir()
                profile = root / "profiles" / "sample.conf"
                previous = 'IMAGEBUILDER_URL="https://example.org/old-imagebuilder.tar.zst"'
                profile.write_text(previous + '\nSRC_BRANCH="openwrt-25.12"\n', encoding="utf-8")
                code = (builder + "\n"
                        + 'C_LBL= C_RST= C_KEY= C_VAL= C_GRY= C_ERR= C_OK= C_CYAN= C_YEL=\n'
                        + 'L_IB_UPDATE_ASK= L_IB_UPDATE_PROMPT= L_IB_UPDATE_OK= L_K_STAY=\n'
                        + 'BUILD_MODE=SOURCE CLI_CMD="" SELECTED_CONF=sample.conf\n'
                        + 'check_dir() { mkdir -p "$1"; }\n'
                        + 'run_container() { :; }\n'
                        + 'sleep() { :; }\n'
                        + 'fix_output_ownership() { :; }\n'
                        + 'run_compose() {\n'
                        + '  if [[ " $* " == *" up "* ]]; then\n'
                        + '    mkdir -p "$HOST_OUTPUT_DIR/new-run"\n'
                        + ('    printf "CONFIG_IB=y\\n" > "$HOST_OUTPUT_DIR/new-run/build.config"\n' if ib
                           else '    printf "# CONFIG_IB is not set\\n" > "$HOST_OUTPUT_DIR/new-run/build.config"\n')
                        + '    printf "archive\\n" > "$HOST_OUTPUT_DIR/new-run/openwrt-imagebuilder.tar.zst"\n'
                        + '  fi\n'
                        + '}\n'
                        + 'build_routine sample.conf\n')
                result = subprocess.run(["bash", "-c", code], input="y\nn\n", text=True, capture_output=True, cwd=td)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                content = profile.read_text(encoding="utf-8")
                if ib:
                    self.assertIn('#' + previous, content)
                    self.assertIn('IMAGEBUILDER_URL="firmware_output/sourcebuilder/sample/new-run/openwrt-imagebuilder.tar.zst"', content)
                    self.assertEqual(sum(line.startswith('IMAGEBUILDER_URL=') for line in content.splitlines()), 1)
                else:
                    self.assertEqual(content, previous + '\nSRC_BRANCH="openwrt-25.12"\n')


if __name__ == "__main__":
    unittest.main()
