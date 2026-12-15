"""Offline APK checks with a real tty and a stub container runtime."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "system" / "apk_scanner.sh"


@unittest.skipIf(os.name == "nt", "Offline runtime fixture uses POSIX shell and a PTY")
class BulkApkScannerTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.packages = self.root / "custom_packages" / "sample"
        self.packages.mkdir(parents=True)
        self.runtime = self.root / "docker"
        self.runtime.write_text(r"""#!/bin/sh
if [ "$1" = info ]; then exit 0; fi
printf '%s\n' "$*" >> "$ROUTERFW_SCAN_CALLS"
printf '  name: demo\n  version: 1.0-beta-r1\n'
if [ -n "$ROUTERFW_TEST_PKG_ARCH" ]; then
    printf '  arch: %s\n' "$ROUTERFW_TEST_PKG_ARCH"
fi
if [ "$ROUTERFW_TEST_DUMP_STATUS" != 0 ]; then
    printf '%s\n' fixture-dump-error >&2
fi
exit "$ROUTERFW_TEST_DUMP_STATUS"
""", encoding="utf-8")
        self.runtime.chmod(0o700)

    def verify(self, name, *, pkg_arch="aarch64_generic", target="aarch64_generic", dump_status="0"):
        import pty

        archive = self.packages / name
        payload = b"apk test fixture"
        archive.write_bytes(payload)
        master, slave = pty.openpty()
        try:
            result = subprocess.run(
                ["bash", str(SCANNER), "sample", target, "--check-only"],
                cwd=self.root, stdin=slave, capture_output=True, timeout=8,
                env={
                    **os.environ,
                    "APK_SCANNER_LANG": "EN",
                    "ROUTERFW_PACKAGE_STATS": str(self.root / "stats"),
                    "ROUTERFW_CONTAINER_RUNTIME": str(self.runtime),
                    "ROUTERFW_SCAN_CALLS": str(self.root / "calls"),
                    "ROUTERFW_TEST_PKG_ARCH": pkg_arch,
                    "ROUTERFW_TEST_DUMP_STATUS": dump_status,
                },
                encoding="utf-8",
            )
        finally:
            os.close(slave)
            os.close(master)
        self.assertIn("run --rm --network none", (self.root / "calls").read_text())
        self.assertIn("/data:ro", (self.root / "calls").read_text())
        self.assertNotIn("Press Enter", result.stdout + result.stderr)
        self.assertNotIn("Rename ", result.stdout + result.stderr)
        self.assertEqual(list(self.packages.iterdir()), [archive])
        self.assertEqual(archive.read_bytes(), payload)
        found, checked, skipped, warnings = (self.root / "stats").read_text().split()
        self.assertEqual((found, checked, skipped), ("1", "1", "0"))
        self.assertEqual(int(warnings) > 0, result.returncode != 0)
        details = (self.root / "stats.details").read_text(encoding="utf-8")
        tag = r"(?:ERROR|WARNING)" if warnings != "0" else "CHECKED"
        self.assertRegex(details, rf"\[{tag}\] ")
        self.assertIn(name, details)
        return result

    def test_empty_batch_profile_is_counted_without_console_noise(self):
        report = self.root / "stats"
        result = subprocess.run(
            ["bash", str(SCANNER), "sample", "aarch64_generic", "--check-only"],
            cwd=self.root, capture_output=True, timeout=8,
            env={**os.environ, "ROUTERFW_PACKAGE_STATS": str(report)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), b"")
        self.assertEqual(report.read_text().split(), ["0", "0", "0", "0"])

    def test_scanner_waits_once_in_menu_and_standalone(self):
        import pty

        for filename in ("_Builder.sh", "system/version.env", "system/apk_scanner.sh",
                         "system/lang/en.env", "system/lang/helper.en.env", "system/lang/helper.sh"):
            target = self.root / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / filename, target)
        (self.root / "profiles").mkdir()
        (self.root / "profiles/sample.conf").write_bytes(b'SRC_ARCH="aarch64_generic"\n')
        (self.packages / "demo-1.0-beta-r1.apk").write_bytes(b"fixture")
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"],
                   ROUTERFW_TEST_MODE="1", ROUTERFW_RUNTIME="docker", ROUTERFW_NO_CLS="1",
                   ROUTERFW_CONTAINER_RUNTIME=str(self.runtime), APK_SCANNER_LANG="EN",
                   ROUTERFW_SCAN_CALLS=str(self.root / "calls"), ROUTERFW_TEST_DUMP_STATUS="0",
                   ROUTERFW_TEST_PKG_ARCH="aarch64_generic", TERM="dumb")
        env.pop("ROUTERFW_APK_MENU_WAITS", None)
        for args, keys, expected in (
            (["./_Builder.sh", "--lang=EN"], b"S\n1\n\n0\ny\nx\n", "Press Enter to continue"),
            (["system/apk_scanner.sh", "sample", "aarch64_generic"], b"\n", "Press Enter to close"),
        ):
            with self.subTest(script=args[0]):
                master, slave = pty.openpty()
                try:
                    os.write(master, keys)
                    result = subprocess.run(["bash", *args], cwd=self.root, env=env, stdin=slave,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                            encoding="utf-8", timeout=12)
                finally:
                    os.close(slave)
                    os.close(master)
                self.assertEqual(result.returncode, 0, result.stdout[-800:])
                self.assertIn("DONE: 1 scanned", result.stdout)
                self.assertEqual(result.stdout.count("Press Enter"), 1)
                self.assertIn(expected, result.stdout)

    def test_valid_package_runs_read_only_without_waiting(self):
        result = self.verify("demo-1.0-beta-r1.apk")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_name_mismatch_requires_manual_correction_without_renaming(self):
        result = self.verify("wrong.apk")
        self.assertEqual(result.returncode, 1)
        self.assertIn("NAME MISMATCH", result.stdout)

    def test_architecture_mismatch_blocks_build(self):
        result = self.verify("demo-1.0-beta-r1.apk", pkg_arch="mips_24kc")
        self.assertEqual(result.returncode, 1)
        self.assertIn("ARCHITECTURE MISMATCH", result.stdout)

    def test_missing_package_architecture_blocks_build(self):
        result = self.verify("demo-1.0-beta-r1.apk", pkg_arch="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Metadata parse failed", result.stdout)

    def test_missing_target_architecture_allows_only_universal_packages(self):
        result = self.verify("demo-1.0-beta-r1.apk", target="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unchecked", result.stdout)
        result = self.verify("demo-1.0-beta-r1.apk", target="", pkg_arch="noarch")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_failed_runtime_does_not_pass_even_with_parseable_output(self):
        result = self.verify("demo-1.0-beta-r1.apk", dump_status="23")
        self.assertEqual(result.returncode, 1)
        self.assertIn("fixture-dump-error", result.stderr)
        self.assertIn("Metadata parse failed", result.stdout)

    def test_windows_client_receives_binary_apk_without_a_bind_mount(self):
        import json
        import sys

        runtime = self.root / "docker.exe"
        packet = self.packages / "demo-1.0-beta-r1.apk"
        payload = b"APK\x00\xff\r\n\x1a"
        packet.write_bytes(payload)
        runtime.write_text(f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
if sys.argv[1:] == ["info"]:
    sys.exit(0)
Path("bytes-in").write_bytes(sys.stdin.buffer.read())
Path("args").write_text(json.dumps(sys.argv[1:]))
print("  name: demo\\n  version: 1.0-beta-r1\\n  arch: aarch64_generic")
sys.exit(int(os.environ["SCAN_STATUS"]))
""", encoding="utf-8")
        runtime.chmod(0o700)
        for status in ("0", "7"):
            with self.subTest(status=status):
                result = subprocess.run(
                    ["bash", str(SCANNER), "sample", "aarch64_generic", "--check-only"],
                    cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
                    env={**os.environ, "APK_SCANNER_LANG": "EN", "SCAN_STATUS": status,
                         "ROUTERFW_CONTAINER_RUNTIME": str(runtime)}, encoding="utf-8",
                )
                self.assertEqual(result.returncode, int(status != "0"), result.stdout + result.stderr)
                self.assertEqual((self.root / "bytes-in").read_bytes(), payload)
                self.assertEqual(packet.read_bytes(), payload)
                args = json.loads((self.root / "args").read_text())
                self.assertEqual(args[:8], ["run", "--rm", "-i", "--network", "none",
                                            "alpine:latest", "sh", "-c"])
                self.assertIn("apk adbdump /tmp/routerfw-scan.apk", args[8])
                self.assertEqual(len(args), 9)

    def test_bulk_does_not_fall_back_to_another_engine(self):
        (self.packages / "demo-1.0-beta-r1.apk").write_bytes(b"fixture")
        self.runtime.write_text("#!/bin/sh\nprintf '%s\\n' exact-engine-unreachable >&2\nexit 2\n")
        alternate = self.root / "docker.exe"
        alternate.write_text("#!/bin/sh\ntouch alternate-started\n")
        alternate.chmod(0o700)
        result = subprocess.run(
            ["bash", str(SCANNER), "sample", "aarch64_generic", "--check-only"],
            cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
            env={
                **os.environ,
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "APK_SCANNER_LANG": "EN",
                "ROUTERFW_CONTAINER_RUNTIME": "docker",
            },
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("exact-engine-unreachable", result.stderr)
        self.assertFalse((self.root / "alternate-started").exists())

    def test_launcher_skips_invalid_profile_without_attempting_compose(self):
        for name in (
            "_Builder.sh", "system/version.env", "system/apk_scanner.sh",
            "system/lang/en.env", "system/lang/helper.en.env", "system/lang/helper.sh",
        ):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        profiles = self.root / "profiles"
        profiles.mkdir()
        (profiles / "sample.conf").write_text(
            'IMAGEBUILDER_URL="example.invalid/archive.tar.zst"\nSRC_ARCH="mips_24kc"\n',
            encoding="utf-8",
        )
        (self.packages / "demo-1.0-beta-r1.apk").write_bytes(b"fixture")
        log = self.root / "calls"
        result = subprocess.run(
            ["bash", "./_Builder.sh", "--lang=EN", "ib", "build", "sample"],
            cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
            env={
                **os.environ,
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "ROUTERFW_BATCH_IB": "1",
                "ROUTERFW_NO_CLS": "1",
                "ROUTERFW_RUNTIME": "docker",
                "ROUTERFW_TEST_MODE": "1",
                "ROUTERFW_SCAN_CALLS": str(log),
                "ROUTERFW_TEST_PKG_ARCH": "aarch64_generic",
                "ROUTERFW_TEST_DUMP_STATUS": "0",
            },
            encoding="utf-8",
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn("ARCHITECTURE MISMATCH", output)
        self.assertNotIn("Press Enter", output)
        self.assertEqual(len(log.read_text().splitlines()), 1)
        self.assertIn("run --rm --network none", log.read_text())

    def test_launcher_wires_check_only_and_returns_before_compose_on_failure(self):
        launcher = (ROOT / "_Builder.sh").read_text()
        block = launcher.split("# === APK SCANNER (", 1)[1]
        bulk = block.split('if [[ "${ROUTERFW_BATCH_IB:-0}" == 1 ]]; then', 1)[1].split("\n            else", 1)[0]
        self.assertIn("--check-only </dev/null", bulk)
        self.assertIn("return 1", bulk)
        self.assertNotIn("read -r", bulk)
