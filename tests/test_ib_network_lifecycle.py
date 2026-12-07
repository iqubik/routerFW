#!/usr/bin/env python3
"""Exercise full SH batch Image Builder Compose lifecycle with an isolated stub."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from bash_runner import bash_environment, bash_executable
import temp_support  # noqa: F401

REPO = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.name == "nt", "uses Linux process groups and GNU timeout")
class BatchImageBuilderNetworkTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix="routerfw-ib-project-")
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        for directory in ("bin", "profiles", "system/lang", "firmware_output/imagebuilder/fixture"):
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        for name in ("_Builder.sh", "system/lang/en.env", "system/version.env"):
            shutil.copyfile(REPO / name, self.root / name)
        (self.root / "profiles/fixture.conf").write_text(
            'PROFILE_NAME="fixture"\nTARGET_PROFILE="fixture"\nSRC_TARGET="fixture"\n'
            'SRC_ARCH="x86_64"\nIMAGEBUILDER_URL="https://example.invalid/imagebuilder.tar.zst"\n',
            encoding="utf-8",
        )
        self.output = self.root / "firmware_output/imagebuilder/fixture/retained"
        self.output.write_text("retained", encoding="utf-8")
        self.trace = self.root / "compose-trace"
        fake = self.root / "bin/docker"
        fake.write_text(
            """#!/bin/sh
printf '%s\n' "$*" >> "$RF_TEST_TRACE"
case " $* " in
  *" down "*)
    if [ -e "$RF_TEST_UP" ]; then exit "${RF_TEST_POSTDOWN_RC:-0}"; fi
    exit "${RF_TEST_PREDOWN_RC:-0}" ;;
  *" up "*)
    : > "$RF_TEST_UP"
    if [ "${RF_TEST_UP_BLOCK:-0}" = 1 ]; then
        sleep 100
    fi
    exit "${RF_TEST_UP_RC:-0}" ;;
  *" run "*) exit "${RF_TEST_OWNERSHIP_RC:-0}" ;;
  *) exit 98 ;;
esac
""", encoding="utf-8")
        fake.chmod(0o755)
        self.command = [bash_executable(), "./_Builder.sh", "--lang=EN", "ib", "build", "fixture"]

    def environment(self, **overrides):
        env = os.environ.copy()
        for name in ("ROUTERFW_TEST_BUILD_STATUS", "ROUTERFW_TEST_COMPOSE_LOG",
                     "ROUTERFW_TEST_COMPOSE_BASE", "ROUTERFW_TEST_COMPOSE_PROVIDER",
                     "ROUTERFW_ACCEPTANCE_PROJECT", "ROUTERFW_IB_APK_POLICY"):
            env.pop(name, None)
        env.update(
            PATH=str(self.root / "bin") + os.pathsep + env["PATH"],
            ROUTERFW_TEST_MODE="1", ROUTERFW_NO_CLS="1", ROUTERFW_RUNTIME="docker",
            ROUTERFW_BATCH_IB="1", TERM="dumb", RF_TEST_TRACE=str(self.trace),
            RF_TEST_UP=str(self.root / "started"), **overrides,
        )
        return bash_environment(env)

    def invoke(self, **overrides):
        return subprocess.run(
            self.command, cwd=self.root, env=self.environment(**overrides),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=15, text=True,
        )

    def assert_targeted(self, expected):
        calls = self.trace.read_text(encoding="utf-8").splitlines()
        actions = []
        for call in calls:
            argv = call.split()
            self.assertEqual(argv[:5], ["compose", "-f", "system/docker-compose.yaml", "-p", "build_fixture"])
            self.assertNotIn("-v", argv)
            self.assertNotIn("--volumes", argv)
            self.assertNotIn("prune", argv)
            actions.append(argv[5])
            if argv[5] == "up":
                idx = argv.index("--exit-code-from")
                self.assertEqual(argv[idx + 1:], ["builder-openwrt", "builder-openwrt"])
        self.assertEqual(actions, expected)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "retained")

    def test_down_follows_success_and_ownership_repair(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_targeted(["down", "up", "run", "down"])

    def test_down_follows_build_failure_without_losing_status(self):
        result = self.invoke(RF_TEST_UP_RC="28", RF_TEST_POSTDOWN_RC="31")
        self.assertEqual(result.returncode, 28, result.stdout + result.stderr)
        self.assertIn("build_fixture (31)", result.stderr)
        self.assert_targeted(["down", "up", "down"])

    def test_cleanup_failure_cannot_report_successful_build(self):
        result = self.invoke(RF_TEST_POSTDOWN_RC="31")
        self.assertEqual(result.returncode, 31, result.stdout + result.stderr)
        self.assert_targeted(["down", "up", "run", "down"])

    def test_failure_to_release_previous_project_blocks_build(self):
        result = self.invoke(RF_TEST_PREDOWN_RC="31")
        self.assertEqual(result.returncode, 31, result.stdout + result.stderr)
        self.assert_targeted(["down"])

    def test_timeout_term_releases_only_this_project(self):
        with subprocess.Popen(
            self.command, cwd=self.root, env=self.environment(RF_TEST_UP_BLOCK="1"),
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True,
        ) as process:
            try:
                until = time.monotonic() + 10
                while not (self.root / "started").exists() and time.monotonic() < until:
                    time.sleep(0.02)
                self.assertTrue((self.root / "started").exists(), "stub build did not start")
                os.killpg(process.pid, signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 143, stdout + stderr)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=5)
        self.assert_targeted(["down", "up", "down"])


if __name__ == "__main__":
    unittest.main()
