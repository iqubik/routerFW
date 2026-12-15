"""Run Windows APK scanner via real PowerShell with a harmless fake runtime."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

if os.name != "nt":
    import pty

PS = os.environ.get("ROUTERFW_TEST_POWERSHELL") or shutil.which("pwsh")
SCANNER = Path(__file__).resolve().parents[1] / "system" / "apk_scanner.ps1"


@unittest.skipUnless(PS and os.name != "nt", "PowerShell and POSIX PTY/runtime fixture required")
class ApkBulkWindowsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profile = self.root / "custom_packages" / "fake_profile"
        self.profile.mkdir(parents=True)
        self.runtime = self.root / "docker"
        self.runtime.write_text(
            "#!/bin/sh\n"
            'printf "%s\\n" "$@" > "$ROUTERFW_STUB_CALLS"\n'
            'if [ "$1" = info ]; then exit 0; fi\n'
            "printf '  name: sample-pkg\\n  version: 1.0-2-r1\\n'\n"
            'if [ "$ROUTERFW_STUB_ARCH" != MISSING ]; then '
            'printf "  arch: %s\\n" "$ROUTERFW_STUB_ARCH"; fi\n'
            'if [ "$ROUTERFW_STUB_RC" -ne 0 ]; then '
            "printf '%s\\n' 'fixture backend failed' >&2; fi\n"
            'exit "$ROUTERFW_STUB_RC"\n',
            encoding="utf-8",
        )
        self.runtime.chmod(0o755)
        self.apk = self.profile / "sample-pkg-1.0-2-r1.apk"
        self.apk.write_bytes(b"fixture")
        self.calls = self.root / "calls"

    def run_scanner(self, *, pkg_arch="aarch64_generic", target="aarch64_generic",
                    runtime=None, rc=0, check_only=True, key=None, menu_waits=False, tty_enter=False):
        env = dict(os.environ, HOME=str(self.root), XDG_CACHE_HOME=str(self.root), PATH=f"{self.root}{os.pathsep}{os.environ['PATH']}",
                   ROUTERFW_CONTAINER_RUNTIME=str(runtime or self.runtime),
                   ROUTERFW_STUB_CALLS=str(self.calls), ROUTERFW_STUB_ARCH=pkg_arch,
                   ROUTERFW_PACKAGE_STATS=str(self.root / "stats"),
                   ROUTERFW_STUB_RC=str(rc))
        env.pop("ROUTERFW_APK_MENU_WAITS", None)
        if menu_waits:
            env["ROUTERFW_APK_MENU_WAITS"] = "1"
        if not check_only:
            env.pop("ROUTERFW_PACKAGE_STATS")
        args = [PS, "-NoProfile", "-File", str(SCANNER), "-ProfileID", "fake_profile",
                "-Lang", "EN"]
        if target:
            args += ["-TargetArch", target]
        if check_only:
            args.append("-CheckOnly")
        # Give PowerShell a genuine TTY, but don't send Enter in unattended mode.
        if key:
            return subprocess.run(args, cwd=self.root, env=env, input=key,
                                  capture_output=True, timeout=15, text=True)
        master, slave = pty.openpty()
        try:
            if tty_enter:
                os.write(master, b"\n")
            return subprocess.run(args, cwd=self.root, env=env, stdin=slave,
                                  capture_output=True, timeout=15, text=True)
        finally:
            os.close(slave)
            os.close(master)

    def test_no_terminal_wait_or_network_even_on_success(self):
        result = self.run_scanner()
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual((self.root / "stats").read_text().split(), ["1", "1", "0", "0"])
        self.assertNotIn("Press Enter", result.stdout)
        self.assertEqual(self.calls.read_text().splitlines(), [
            "run", "--rm", "--network", "none", "-v", f"{self.profile}:/data:ro",
            "alpine:latest", "apk", "adbdump", "/data/sample-pkg-1.0-2-r1.apk",
        ])

    def test_mismatch_refuses_to_mutate_packages(self):
        wrong = self.apk.with_name("wrong.apk")
        self.apk.rename(wrong)
        result = self.run_scanner()
        self.assertEqual(result.returncode, 1)
        self.assertEqual((self.root / "stats").read_text().split(), ["1", "1", "0", "1"])
        self.assertIn(self.apk.stem, result.stdout)
        self.assertEqual(wrong.read_bytes(), b"fixture")
        self.assertFalse(self.apk.exists())

    def test_runtime_failure_with_plausible_stdout_still_fails(self):
        result = self.run_scanner(rc=87)
        self.assertEqual(result.returncode, 1)
        self.assertIn("fixture backend failed", result.stderr)
        self.assertIn("exit=87", result.stdout)

    def test_no_fallback_to_available_docker(self):
        result = self.run_scanner(runtime=self.root / "absent")
        self.assertEqual(result.returncode, 1)
        self.assertFalse(self.calls.exists())

    def test_missing_and_incompatible_architecture_fail(self):
        for arch, target in (("MISSING", "aarch64_generic"), ("x86_64", "aarch64_generic"),
                             ("aarch64_generic", "")):
            with self.subTest(arch=arch, target=target):
                result = self.run_scanner(pkg_arch=arch, target=target)
                self.assertEqual(result.returncode, 1, (result.stdout, result.stderr))
        result = self.run_scanner(pkg_arch="noarch", target="")
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))

    def test_empty_profile_needs_no_runtime(self):
        self.apk.unlink()
        result = self.run_scanner(runtime=self.root / "absent")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "")
        self.assertEqual((self.root / "stats").read_text().split(), ["0", "0", "0", "0"])
        self.assertFalse(self.calls.exists())

    def test_single_profile_still_prompts_and_renames(self):
        # An intentionally wrong filename exercises the interactive rename prompt.
        self.apk.rename(self.apk.with_name("wrong.apk"))
        result = self.run_scanner(check_only=False, key="y\n")
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual(self.apk.read_bytes(), b"fixture")

    def test_scanner_pause_belongs_to_the_menu_or_the_standalone_tool(self):
        # У меню S своя пауза. Самостоятельный запуск с терминала ждёт Enter.
        prompt = "Press Enter to close the scanner."
        child = self.run_scanner(check_only=False, menu_waits=True)
        self.assertEqual(child.returncode, 0, (child.stdout, child.stderr))
        self.assertNotIn(prompt, child.stdout)
        standalone = self.run_scanner(check_only=False, tty_enter=True)
        self.assertEqual(standalone.returncode, 0, (standalone.stdout, standalone.stderr))
        self.assertEqual(standalone.stdout.count(prompt), 1, standalone.stdout)


if __name__ == "__main__":
    unittest.main()
