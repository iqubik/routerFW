#!/usr/bin/env python3
# file: tests/test_profile_state.py
"""Functional state/s regression and cross-platform read-only scanner contract."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
import temp_support
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class StateScannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="routerfw-state-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "profiles").mkdir()
        (self.root / "profiles/a.conf").write_text(
            'SRC_ARCH="aarch64_generic"\n# SRC_ARCH="stale_arch"\n', encoding="utf-8")
        (self.root / "profiles/c.conf").write_text(
            'SRC_ARCH="old_arch"\n  export SRC_ARCH=\'mips_24kc\' # active\nOTHER_SRC_ARCH="unused_arch"\n',
            encoding="utf-8")
        (self.root / "profiles/d.conf").write_text(
            'export SRC_ARCH="old_arch"\nSRC_ARCH=x86_64\n', encoding="utf-8")
        (self.root / "profiles/e.conf").write_text(
            'SRC_ARCH="old_arch"\nSRC_ARCH=""\n', encoding="utf-8")
        (self.root / "profiles/b.conf").write_text('PROFILE_NAME="empty"\n', encoding="utf-8")
        for item in ("custom_files/a/etc/config/network", "src_packages/a/pkg/Makefile",
                     "custom_patches/a/patch.diff", "firmware_output/imagebuilder/a/image.bin",
                     "firmware_output/sourcebuilder/a/firmware.img",
                     "firmware_output/sourcebuilder/a/manual_config", "custom_files/a/hooks.sh"):
            target = self.root / item
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("test\n", encoding="utf-8")
        # A directory by itself must not count as a BAT F/P/S/X/OI/OS file.
        (self.root / "custom_packages/a/empty-folder").mkdir(parents=True)
        (self.root / "firmware_output/imagebuilder/b/empty-folder").mkdir(parents=True)

    def assert_active_arches(self, output):
        for value in ("aarch64_generic", "mips_24kc", "x86_64"):
            self.assertIn(value, output)
        for value in ("stale_arch", "old_arch", "unused_arch"):
            self.assertNotIn(value, output)

    @unittest.skipUnless(os.name == "nt", "Native cmd reader is tested on Windows")
    def test_batch_menu_and_scanner_read_only_active_arch(self):
        bat = (REPO / "_Builder.bat").read_text(encoding="utf-8-sig")
        start = bat.index("\n:READ_PROFILE_ARCH\n")
        function = bat[start:bat.index("\n:CHECK_DIR\n", start)]
        command = '''
@echo off
setlocal EnableDelayedExpansion
for %%P in (a c d e) do (
    set "ARCH=unknown"
    call :READ_PROFILE_ARCH "%%P.conf" ARCH
    echo !ARCH!
)
exit /b
'''
        probe = self.root / "arch.cmd"
        probe.write_bytes((command + function + "\n").replace("\n", "\r\n").encode())
        result = subprocess.run(["cmd.exe", "/d", "/c", "arch.cmd"], capture_output=True,
                                cwd=self.root, timeout=12, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["aarch64_generic", "mips_24kc", "x86_64", "unknown"])
        # Интерактивный сканер и IB проверяют тот же профиль, что и import.
        self.assertIn('call :READ_PROFILE_ARCH "!SEL_CONF!" TMP_ARCH', bat)
        self.assertIn('call :READ_PROFILE_ARCH "%CONF_FILE%" TMP_ARCH', bat)

    def test_sh_scanners_share_active_assignment_reader(self):
        from bash_runner import bash_environment, bash_executable
        sh = (REPO / "_Builder.sh").read_text(encoding="utf-8")
        start = sh.index("\nsource_profile_value() {")
        function = sh[start:sh.index("\nsource_output_snapshot()", start)]
        command = function + '\nfor p in a c d e; do source_profile_value SRC_ARCH "profiles/$p.conf"; done'
        result = subprocess.run([bash_executable(), "-c", command], capture_output=True,
                                env=bash_environment(), cwd=self.root, timeout=12, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["aarch64_generic", "mips_24kc", "x86_64", ""])
        self.assertIn('pkg_arch=$(source_profile_value SRC_ARCH "profiles/$conf_file")', sh)
        self.assertIn('sel_arch=$(source_profile_value SRC_ARCH "profiles/$sel_conf")', sh)

    @staticmethod
    def embedded_scanner():
        lines = (REPO / "_Builder.bat").read_text(encoding="utf-8-sig").splitlines()
        start = lines.index("::PSPROFILESTATE:BEGIN") + 1
        end = lines.index("::PSPROFILESTATE:END", start)
        prefix = "::PSPROFILESTATE:"
        body = lines[start:end]
        if any(not line.startswith(prefix) for line in body):
            raise AssertionError("Malformed embedded profile-state scanner")
        return "\n".join(line[len(prefix):] for line in body) + "\n"

    def test_power_shell_scanner_checks_real_files_and_reports_phases(self):
        if os.name != "nt":
            self.skipTest("Native Windows PowerShell behavior is exercised on Windows CI")
        script = self.root / "profile_state_embedded.ps1"
        embedded = self.embedded_scanner()
        canonical = (REPO / "system/profile_state.ps1").read_text(encoding="utf-8-sig").splitlines()
        if canonical[-1].startswith("# checksum:MD5="):
            canonical.pop()
        self.assertEqual(embedded, "\n".join(canonical) + "\n")
        script.write_text(embedded, encoding="utf-8")
        p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                            "-ExecutionPolicy", "Bypass", "-File", str(script),
                            "-Root", str(self.root)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=25,
                           env={**os.environ, "ROUTERFW_STATE_PROFILE": "1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), [
            "a|aarch64_generic|10111111", "b|--------|00000000",
            "c|mips_24kc|00000000", "d|x86_64|00000000", "e|--------|00000000"
        ])
        self.assertIn("[STATE-PROFILE] a arch=", p.stderr)
        self.assertIn("scan-total=", p.stderr)

    def test_batch_state_runs_embedded_scanner(self):
        if os.name != "nt":
            self.skipTest("Native Batch execution is exercised on Windows CI")
        (self.root / "system/lang").mkdir(parents=True)
        # Для source-only профиля неоткуда брать архитектуру, кроме SRC_TARGET.
        source = self.root / "profiles/source.conf"
        source.write_bytes('# Пример: SRC_ARCH="unused_arch"\nSRC_TARGET="ath79"\nSRC_SUBTARGET="generic"\n'.encode())
        # Холодный source остаётся для проверки миграции; остальным
        # профилям не нужен повторный запуск PowerShell для заготовки прав.
        seeded = b"#!/bin/sh\n# fixture-sentinel\nexit 0\n"
        for name in "abcde":
            permissions = self.root / "custom_files" / name / "etc/uci-defaults/99-permissions.sh"
            permissions.parent.mkdir(parents=True, exist_ok=True)
            permissions.write_bytes(seeded)
        shutil.copy2(REPO / "_Builder.bat", self.root / "_Builder.bat")
        for name in ("en.env", "ru.env"):
            shutil.copy2(REPO / "system/lang" / name, self.root / "system/lang" / name)
        shutil.copy2(REPO / "system/version.env", self.root / "system/version.env")
        p = subprocess.run(
            ["cmd.exe", "/d", "/c", "_Builder.bat --lang=EN state"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            env={**os.environ, "ROUTERFW_TEST_MODE": "1", "ROUTERFW_NO_CLS": "1",
                 "ROUTERFW_STATE_PROFILE": "1", "TERM": "dumb"},
        )
        self.assertEqual(p.returncode, 0, p.stderr[-1200:] + p.stdout[-1200:])
        output = ANSI.sub("", p.stdout)
        self.assert_active_arches(output)
        self.assertIn("F·SMHX", output)
        text = source.read_text(encoding="utf-8")
        self.assertIn('# Пример: SRC_ARCH="unused_arch"', text)
        self.assertIn('\nSRC_ARCH="mips_24kc"\n', text)
        self.assertRegex(output, r'\bsource\s+mips_24kc\b')
        self.assertTrue((self.root / "custom_files/source/etc/uci-defaults/99-permissions.sh").is_file())
        self.assertEqual((self.root / "custom_files/a/etc/uci-defaults/99-permissions.sh").read_bytes(), seeded)
        self.assertIn("[STATE-PROFILE] a arch=", p.stderr)
        self.assertIn("[STATE-PROFILE] scan-total=", p.stderr)

    def test_sh_state_reports_first_file_in_deep_output_and_opt_in_timing(self):
        if os.name == "nt":
            self.skipTest("SH functional test is exercised by Linux/WSL runner")
        (self.root / "system/lang").mkdir(parents=True)
        for file in ("_Builder.sh",):
            shutil.copy2(REPO / file, self.root / file)
        for file in ("system/lang/en.env", "system/lang/ru.env", "system/version.env"):
            shutil.copy2(REPO / file, self.root / file)
        for command in ("state", "s"):
            with self.subTest(command=command):
                p = subprocess.run(["bash", "./_Builder.sh", "--lang=EN", command],
                                   cwd=self.root, capture_output=True, text=True,
                                   timeout=25,
                                   env={**os.environ, "ROUTERFW_TEST_MODE": "1",
                                        "ROUTERFW_STATE_PROFILE": "1", "TERM": "dumb"})
                self.assertEqual(p.returncode, 0, p.stderr[-1200:] + p.stdout[-1200:])
                output = ANSI.sub("", p.stdout)
                # Source tree has a file in every marked group except packages.
                self.assert_active_arches(output)
                self.assertIn("F·SMHX | OI OS", output)
                self.assertNotIn("FPSMHX | OI OS", output)
                self.assertIn("[STATE-PROFILE] a arch=", p.stderr)
                self.assertIn("[STATE-PROFILE] scan-total=", p.stderr)

    def test_legends_match_state_column_order_in_all_catalogs(self):
        for name in ("en.env", "ru.env", "fa.env", "zh.env",
                     "en.sh.env", "ru.sh.env", "en.bat.env", "ru.bat.env"):
            with self.subTest(catalog=name):
                lines = (REPO / "system/lang" / name).read_text(encoding="utf-8-sig").splitlines()
                legend = next(line for line in lines if line.startswith("L_LEGEND_TEXT="))
                marks = re.findall(r"(?:\}|%)([FPSMHX])(?:\$?\{C_RST\}|%C_RST%)", legend)
                self.assertEqual("".join(marks), "FPSMHX")

    def test_state_scanner_is_embedded_and_not_packaged_separately(self):
        self.assertNotIn('system/profile_state.ps1', (REPO / '_packer.sh').read_text(encoding="utf-8"))
        self.assertNotIn('system/profile_state.ps1', (REPO / '_packer.bat').read_text(encoding="utf-8-sig"))
        self.assertIn("::PSPROFILESTATE:BEGIN", (REPO / "_Builder.bat").read_text(encoding="utf-8-sig"))
        self.assertIn('state_file_present "firmware_output', (REPO / '_Builder.sh').read_text())


if __name__ == "__main__":
    unittest.main()
