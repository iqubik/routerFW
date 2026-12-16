"""Offline contracts for the public tag check used by both Builder menus."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import shutil
import tempfile
import unittest

from bash_runner import bash_environment, bash_executable
from prompt_support import run_prompt
from test_profile_pickers import ANSI

ROOT = Path(__file__).resolve().parents[1]


def cases():
    return (
        ("4.80", ["4.09", "4.70", "v4.81", "9.0-rc1", "4.04_hotfix"], "new 4.81"),
        ("4.80", ["v4.80.0", "4.79", "99.1-beta"], "current"),
        ("4.80", ["4.81.0", "4.100", "v4.99.99"], "new 4.100"),
        ("4.80", ["4.80.01", "v04.080.0"], "new 4.80.01"),
        ("4.80", ["4.71", "4.81-rc1", "4.70"], "ahead 4.71"),
        ("4.80", ["4.81-rc1", "nightly", "4.81 & exit"], "unknown"),
        ("4.80", [], "unknown"),
        ("invalid", ["4.81"], "unknown"),
    )


class UpdateStatus(unittest.TestCase):
    def assert_contract(self, command):
        for current, tags, expected in cases():
            with self.subTest(current=current, tags=tags):
                payload = json.dumps([
                    {"ref": "refs/heads/99.0"},
                    *({"ref": "refs/tags/" + tag} for tag in tags),
                ])
                result = subprocess.run(
                    command + [current], input=payload, cwd=ROOT, timeout=15,
                    env=bash_environment(), capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)

    def test_bash_compares_tags_numerically(self):
        self.assert_contract([bash_executable(), "system/check_update.sh", "--compare"])

    @unittest.skipUnless(os.name == "nt", "Windows PowerShell required")
    def test_powershell_compares_same_tags(self):
        self.assert_contract([
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", "system/check_update.ps1", "-Compare", "-Current",
        ])

    def test_native_builder_header_renders_cached_status_without_a_network_process(self):
        bat = os.name == "nt"
        builder = "_Builder.bat" if bat else "_Builder.sh"
        command = (["cmd.exe", "/d", "/c", "call", builder] if bat
                   else [bash_executable(), "./" + builder])
        channel = "bat" if bat else "sh"
        for record, label in (
            ("4.80 new 4.81", "Update: 4.81"),
            ("4.80 current", "Tags: up to date"),
            ("4.80 ahead 4.71", "Dev build | Latest tag: 4.71"),
            ("4.80 ahead 4.71 hacked", "Not checked"),
            ("4.80 unknown", "Not checked"),
            ("4.79 current", "Not checked"),
            (None, "Checking"),
        ):
            with self.subTest(record=record), tempfile.TemporaryDirectory() as directory:
                dest = Path(directory)
                for name in (builder, "system/lang/en.env"):
                    target = dest / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / name, target)
                (dest / "system/version.env").write_bytes(b"ROUTERFW_VERSION=4.80\n")
                # The worker must not be invoked in TEST_MODE.
                helper = dest / ("system/check_update.ps1" if bat else "system/check_update.sh")
                helper.write_text(
                    ("[IO.File]::WriteAllText('worker-ran','1')\n" if bat
                     else "touch worker-ran\n"), encoding="ascii",
                )
                (dest / "tmp").mkdir()
                (dest / "profiles").mkdir()
                eol = b"\r\n" if bat else b"\n"
                # Старый кэш мог помечать dev-сборку как актуальный релиз.
                (dest / f"tmp/routerfw-update-{channel}.txt").write_bytes(b"4.80 current" + eol)
                if record is not None:
                    (dest / f"tmp/routerfw-update-{channel}-v2.txt").write_bytes(
                        record.encode("ascii") + eol
                    )
                env = bash_environment(dict(os.environ, ROUTERFW_TEST_MODE="1",
                                                ROUTERFW_NO_CLS="1",
                                                ROUTERFW_RUNTIME="docker", TERM="dumb"))
                env.pop("ROUTERFW_NO_UPDATE", None)
                if bat:
                    proc = run_prompt(
                        command + ["--lang=EN"], cwd=dest, env=env, timeout=30,
                        exchanges=[("⚡ \x1b[0m".encode(), b"0\r\n"),
                                   (b"Exit the program? (Y/n):\x1b[0m", b"Y\r\n")],
                    )
                else:
                    proc = subprocess.run(
                        command + ["--lang=EN"], input=b"0\nY\n", cwd=dest,
                        env=env, timeout=15, stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                    )
                output = ANSI.sub("", proc.stdout.decode("utf-8", "replace"))
                self.assertEqual(proc.returncode, 0, output)
                header = next(line for line in output.splitlines() if "OpenWrt FW" in line)
                self.assertIn("https://github.com/iqubik/routerFW", header)
                self.assertIn(label, header)
                if record == "4.80 ahead 4.71":
                    raw_header = next(line for line in proc.stdout.splitlines()
                                      if b"OpenWrt FW" in line)
                    self.assertIn(b"\x1b[93mDev build", raw_header)
                    self.assertIn(b"\x1b[90m|", raw_header)
                self.assertFalse((dest / "worker-ran").exists())

    def test_release_packers_only_include_the_native_update_helper(self):
        for packer, wanted, unwanted in (
            ("_packer.bat", "ps1", "sh"),
            ("_packer.sh", "sh", "ps1"),
        ):
            content = (ROOT / packer).read_text(encoding="utf-8-sig")
            self.assertIn(f'"system/check_update.{wanted}"', content)
            self.assertNotIn(f'"system/check_update.{unwanted}"', content)
