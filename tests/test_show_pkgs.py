"""Check the package-list helper using isolated opkg databases."""
from pathlib import Path
import os
import tempfile
import unittest
import subprocess

from bash_runner import bash_environment, bash_executable
import temp_support

ROOT = Path(__file__).resolve().parents[1]


class ShowPackagesTests(unittest.TestCase):
    def invoke(self, status, rom=None):
        with tempfile.TemporaryDirectory(prefix="routerfw-show-pkgs-") as work:
            folder = Path(work)
            read = (ROOT / "scripts/show_pkgs.sh").read_text(encoding="utf-8")
            # Substitute fixture paths only; all selection and shell parsing remain real.
            read = read.replace("/usr/lib/opkg/status", "./installed")
            read = read.replace("/lib/opkg/status", "./missing")
            read = read.replace('ROM_STATUS="/rom$STATUS"', 'ROM_STATUS="./rom"')
            (folder / "helper.sh").write_bytes(read.encode())
            if status is not None:
                (folder / "installed").write_bytes(status.encode())
            if rom is not None:
                (folder / "rom").write_bytes(rom.encode())
            env = bash_environment(dict(os.environ, SYS_LANG="EN"))
            env["TMPDIR"] = "."
            result = subprocess.run([bash_executable(), "--posix", "helper.sh"], cwd=folder,
                                    env=env, capture_output=True, timeout=20)
            self.assertEqual(list(folder.glob("routerfw-pkgs.*")), [])
            return result

    def test_missing_database_is_failure_not_empty_success(self):
        result = self.invoke(None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"opkg package database is unavailable", result.stderr)
        self.assertNotIn(b"list is empty", result.stdout)

    def test_empty_rom_keeps_manual_records_and_field_order_is_irrelevant(self):
        result = self.invoke("Version: 1\nPackage: manual-demo\n\n"
                             "Package: auto-demo\nAuto-Installed: yes\n", "")
        self.assertEqual(result.returncode, 0, result.stderr)
        second = result.stdout.split(b"(comparison with the firmware)", 1)[1]
        self.assertIn(b"manual-demo", second)
        self.assertNotIn(b"auto-demo", result.stdout)

    def test_status_distinguishes_removed_live_and_rom_packages(self):
        result = self.invoke("Package: removed\nStatus: deinstall ok config-files\n\n"
                             "Package: absent\nStatus: deinstall ok not-installed\n\n"
                             "Status: install user installed\nPackage: fresh\n\n"
                             "Package: stock\nStatus: install ok installed\n",
                             "Package: fresh\nStatus: deinstall ok not-installed\n\n"
                             "Package: stock\nAuto-Installed: yes\nStatus: install ok installed\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"removed", result.stdout)
        self.assertNotIn(b"absent", result.stdout)
        first, second = result.stdout.split(b"(comparison with the firmware)", 1)
        self.assertIn(b"fresh", first)
        self.assertIn(b"fresh", second)
        self.assertIn(b"stock", first)
        self.assertNotIn(b"stock", second)

    def test_empty_note_uses_filtered_result(self):
        result = self.invoke("Package: kmod-demo\nVersion: 1\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"The v0.2 list is empty", result.stdout)
