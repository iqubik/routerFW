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


def host_handler(platform, fail_write):
    """Фиксируем время и имитируем только отказ атомарной замены исходника."""
    source = (ROOT / ("_Builder." + platform)).read_text(encoding="utf-8-sig")
    if platform == "sh":
        helper = source[source.index("\nsave_menuconfig_profile() {"):source.index("\nrun_menuconfig() {")]
        body = source[source.index("    # --- БЛОК ПОСТ-ОБРАБОТКИ"):source.index("\n# === GRANULAR CLEANUP")]
        text = helper + '\ndate() { echo fixture; }\nsave() {\n' + body + "\nsave\n"
        if fail_write:
            text = text.replace("rename $tmp, $path or die", "die")
        return text.encode("utf-8")
    body = source[source.index(":: --- БЛОК ПОСТ-ОБРАБОТКИ"):source.index("::  CORE BUILDER LOGIC")]
    lines = ["@echo off", "setlocal EnableExtensions EnableDelayedExpansion"]
    for line in body.splitlines():
        if "Get-Date -Format" in line:
            line = '    set "ts=fixture"'
        if fail_write and "[IO.File]::Replace(" in line:
            line = "::PSMENU:        throw 'fixture write failure'"
        lines.append(line)
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


class MenuconfigPersistenceTests(unittest.TestCase):
    def check(self, platform, old, expected, *, failure="", accept=True):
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
            (root / script).write_bytes(host_handler(platform, failure == "write"))
            if platform == "sh":
                cmd = [bash_executable(), "./" + script]
                env = bash_environment(env)
            else:
                cmd = ["cmd.exe", "/d", "/c", "call", script]
            result = subprocess.run(cmd, input=b"Y\n" if accept else b"N\n", env=env, cwd=root,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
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
