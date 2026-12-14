#!/usr/bin/env python3
"""Real interactive APK scanners with a local metadata-only runtime stub."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PS = shutil.which("pwsh") or (shutil.which("powershell.exe") if os.name == "nt" else None)


class ApkScannerInteractive(unittest.TestCase):
    def exercise(self, frontend, status, filename, expected):
        scanner = ROOT / "system" / f"apk_scanner.{frontend}"
        with tempfile.TemporaryDirectory() as work:
            scratch = Path(work)
            packages = scratch / "custom_packages" / "sample"
            packages.mkdir(parents=True)
            original = packages / filename
            original.write_bytes(b"fixture")
            canonical = packages / "demo-1.0-beta-r1.apk"
            if frontend == "ps1":
                args = [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(scanner),
                        "-ProfileID", "sample", "-TargetArch", "mips_24kc", "-Lang", "EN"]
            else:
                args = ["bash", str(scanner), "sample", "mips_24kc"]
            if os.name == "nt":
                runtime = scratch / "metadata.cmd"
                runtime.write_bytes(
                    b'@echo off\r\nif "%1"=="info" exit /b 0\r\n'
                    b'echo   name: demo\r\necho   version: 1.0-beta-r1\r\n'
                    b'echo   arch: mips_24kc\r\nexit /b %DUMP_RC%\r\n'
                )
            else:
                runtime = scratch / "metadata"
                runtime.write_bytes(
                    b'#!/bin/sh\n[ "$1" != info ] || exit 0\n'
                    b"printf '  name: demo\\n  version: 1.0-beta-r1\\n  arch: mips_24kc\\n'\n"
                    b'exit "$DUMP_RC"\n'
                )
                runtime.chmod(0o755)
            result = subprocess.run(
                args, cwd=scratch, capture_output=True, input=b"\n\n", timeout=15,
                env=dict(os.environ, ROUTERFW_CONTAINER_RUNTIME=str(runtime),
                         APK_SCANNER_LANG="EN", SYS_LANG="EN", TERM="dumb", DUMP_RC=str(status)),
            )
            output = result.stdout.decode("utf-8", "replace")
            self.assertEqual(result.returncode, expected, output + repr(result.stderr))
            if expected:
                self.assertIn("Metadata parse failed", output)
                self.assertEqual(original.read_bytes(), b"fixture")
                self.assertFalse(canonical.exists())
            else:
                self.assertEqual(canonical.read_bytes(), b"fixture")
                self.assertFalse(original.exists())

    @unittest.skipIf(os.name == "nt", "Use the PowerShell scanner on Windows")
    def test_shell_interactive_checks_status_and_canonical_name(self):
        for status, expected in ((23, 1), (0, 0)):
            with self.subTest(status=status):
                self.exercise("sh", status, "demo.apk", expected)

    @unittest.skipUnless(PS, "PowerShell unavailable")
    def test_powershell_interactive_checks_status_and_canonical_name(self):
        for status, expected in ((23, 1), (0, 0)):
            with self.subTest(status=status):
                self.exercise("ps1", status, "demo.apk", expected)
