#!/usr/bin/env python3
"""Exercise the actual post-Menuconfig handlers without starting a container."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = ("sh", "bat") if os.name == "nt" else ("sh",)
MANUAL = b'CONFIG_LABEL="O\'Brien $1"\r\n# CONFIG_WIFI is not set\r\n'
BLOCK = b"SRC_EXTRA_CONFIG='" + MANUAL.replace(b"\r", b"").rstrip(b"\n").replace(b"'", b"'\\''") + b"'"


def host_handler(platform, fail_write, interactive):
    """Фиксируем время и имитируем только отказ атомарной замены исходника."""
    source = (ROOT / ("_Builder." + platform)).read_text(encoding="utf-8-sig")
    if platform == "sh":
        helper = source[source.index("\nsave_menuconfig_profile() {"):source.index("\nrun_menuconfig() {")]
        body = source[source.index("    # --- БЛОК ПОСТ-ОБРАБОТКИ"):source.index("\n# === GRANULAR CLEANUP")]
        frame = source[source.index("\nprint_menu_frame() {"):source.index("\nshow_profile_picker() {")]
        screen = source[source.index("\nclear_menu_screen() {"):source.index("\nis_wsl_environment() {")]
        text = helper + frame + screen + '\ndate() { echo fixture; }\nsave() {\n' + body + "\nsave\n"
        if fail_write:
            text = text.replace("rename $tmp, $path or die", "die")
        return text.encode("utf-8")
    body = source[source.index(":: --- БЛОК ПОСТ-ОБРАБОТКИ"):source.index("::  CORE BUILDER LOGIC")]
    lines = ["@echo off", "chcp 65001 >nul", "setlocal EnableExtensions EnableDelayedExpansion"]
    for line in body.splitlines():
        if "Get-Date -Format" in line:
            line = '    set "ts=fixture"'
        if fail_write and "[IO.File]::Replace(" in line:
            line = "::PSMENU:        throw 'fixture write failure'"
        lines.append(line)
    if interactive:
        frame = source[source.index("\n:PRINT_MENU_FRAME\n"):source.index("\n:SHOW_PROFILE_PICKER\n")]
        lines.extend(frame.splitlines())
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


class MenuconfigPersistenceTests(unittest.TestCase):
    def check(self, platform, old, expected, *, failure="", accept=True, interactive=False):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "profiles").mkdir()
            (root / "out").mkdir()
            profile = root / "profiles" / "fixture.conf"
            manual = root / "out" / "manual_config"
            kind = "applied" if accept else "discarded"
            backup = root / "out" / (kind + "_config_fixture.bak")
            profile.write_bytes(old)
            manual.write_bytes(MANUAL)
            if failure == "backup":
                backup.write_bytes(b"keep")
            env = dict(os.environ, CONF_FILE=profile.name, WIN_OUT_PATH="out", CLI_CMD="MENUCONFIG",
                       conf_file=profile.name, out_path="out", RUNNER_SCRIPT="unused.sh", L_K_MOVE_OK="APPLIED_OK")
            script = "_Builder." + platform
            if interactive:
                env.update(CLI_CMD="", SYS_LANG="EN", L_CUR_MODE="Mode", MODE_TITLE="SOURCE BUILDER",
                           L_K_TITLE="MENUCONFIG / SHELL / MC", H_PROF="Profile",
                           L_K_ARCHIVE_BOTH="Archive directory:", L_K_MOVE_ASK="Apply? [y/N]")
            (root / script).write_bytes(host_handler(platform, failure == "write", interactive))
            if platform == "sh":
                cmd = [bash_executable(), "./" + script]
                env = bash_environment(env)
            else:
                cmd = ["cmd.exe", "/d", "/c", "call", script]
            newline = b"\r\n" if platform == "bat" else b"\n"
            answer = (b"Y" if accept else b"N") + newline + (newline if interactive else b"")
            result = subprocess.run(cmd, input=answer, env=env, cwd=root,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
            if interactive:
                self.assertIn("┌─".encode(), result.stdout)
                self.assertIn(b"MENUCONFIG / SHELL / MC [EN]", result.stdout)
                self.assertIn(b"SOURCE BUILDER", result.stdout)
                self.assertIn(b"Archive directory: out", result.stdout)
                self.assertIn(b"Apply? [y/N]", result.stdout)
            self.assertEqual(result.returncode == 0, not failure, result.stdout)
            self.assertEqual(b"APPLIED_OK" in result.stdout, accept and not failure, result.stdout)
            self.assertEqual(profile.read_bytes(), expected)
            self.assertEqual(list(profile.parent.iterdir()), [profile])
            if failure:
                self.assertEqual(manual.read_bytes(), MANUAL)
                if failure == "backup":
                    self.assertEqual(backup.read_bytes(), b"keep")
                else:
                    self.assertFalse(backup.exists())
            else:
                self.assertFalse(manual.exists())
                self.assertEqual(backup.read_bytes(), MANUAL)

    def test_retains_neighbours_and_shell_quoting(self):
        before, after = b"SRC_BRANCH='v19.07.10'\n", b"\r\nSRC_PREBUILT='off'\n"
        for platform in PLATFORMS:
            for current in (b"SRC_EXTRA_CONFIG=", b"SRC_EXTRA_CONFIG='old'", BLOCK,
                            b'SRC_EXTRA_CONFIG="CONFIG_A=y\nCONFIG_B=y"'):
                with self.subTest(platform=platform, current=current):
                    self.check(platform, before + current + after, before + BLOCK + after)
            comment = before + b"# SRC_EXTRA_CONFIG='old'" + after
            with self.subTest(platform=platform, form="comment"):
                self.check(platform, comment, comment + b"\n" + BLOCK + b"\n")
            with self.subTest(platform=platform, form="discard"):
                self.check(platform, comment, comment, accept=False)

    def test_interactive_apply_or_archive_uses_shared_frame(self):
        old = b"SRC_EXTRA_CONFIG='old'\n"
        for platform in PLATFORMS:
            for accept in (True, False):
                with self.subTest(platform=platform, accept=accept):
                    self.check(platform, old, BLOCK + b"\n" if accept else old,
                               accept=accept, interactive=True)

    def test_refusal_keeps_profile_and_manual_copy(self):
        for platform in PLATFORMS:
            for failure in ("duplicate", "unsupported", "write", "backup"):
                old = b"SRC_EXTRA_CONFIG='old'\n"
                if failure == "duplicate":
                    old += old
                if failure == "unsupported":
                    old = b"readonly " + old
                with self.subTest(platform=platform, failure=failure):
                    self.check(platform, old, old, failure=failure)


if __name__ == "__main__":
    unittest.main()
