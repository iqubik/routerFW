#!/usr/bin/env python3
# file: tests/test_apk_case_windows.py
"""Exercise mixed-case APK names through the Windows entry point without Docker."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows PowerShell and cmd runtime fixture required")
class ApkCaseWindows(unittest.TestCase):
    def test_case_only_rename_respects_check_only_and_occupied_names(self):
        (ROOT / "tmp").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="apk-case-", dir=ROOT / "tmp") as work:
            folder = Path(work) / "custom_packages" / "sample"
            folder.mkdir(parents=True)
            stub = Path(work) / "runtime.cmd"
            stub.write_text(
                '@echo off\nif "%1"=="info" exit /b 0\nif not "%1"=="run" exit /b 99\n'
                'echo   name: demo\necho   version: 1.0-beta2-r3\necho   arch: all\nexit /b 0\n',
                encoding="ascii",
            )

            def scan(expected, *extra):
                result = subprocess.run(
                    ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(ROOT / "system" / "apk_scanner.ps1"), "-ProfileID", "sample",
                     "-Lang", "EN", "-TargetArch", "mips_24kc", *extra],
                    cwd=work, input=b"Y\n", capture_output=True, timeout=15,
                    env=dict(os.environ, ROUTERFW_CONTAINER_RUNTIME=str(stub)),
                )
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                return {f.name: f.read_bytes() for f in folder.iterdir()}

            mixed = "Demo-1.0-beta2-r3.apk"
            canonical = mixed.lower()
            (folder / mixed).write_bytes(b"original")
            self.assertEqual(scan(1, "-CheckOnly"), {mixed: b"original"})
            self.assertEqual(scan(0), {canonical: b"original"})
            (folder / "demo.apk").write_bytes(b"other")
            self.assertEqual(scan(1), {canonical: b"original", "demo.apk": b"other"})


if __name__ == "__main__":
    unittest.main()
