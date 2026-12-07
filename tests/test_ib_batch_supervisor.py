"""Exercise the mass IB watchdog with local processes and no Docker daemon."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "_Builder.sh"


@unittest.skipIf(os.name == "nt" or not shutil.which("ps"), "requires POSIX ps and Bash process groups")
class BatchSupervisorTests(unittest.TestCase):
    def run_queue(self, program, timeout_seconds):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # Extract the real scheduler function and its process-group helpers.
            source = SCRIPT.read_text(encoding="utf-8-sig")
            cleanup = source.split("\ncleanup_interrupt() {\n", 1)[1].split("\ntrap cleanup_runtime", 1)[0]
            supervisor = source.split("\nbatch_worker_group() {\n", 1)[1].split("\n# --- Checksum", 1)[0]
            script = root / "supervisor.sh"
            script.write_text(
                "cleanup_runtime() { :; }\ncleanup_interrupt() {\n" + cleanup +
                "\ntrap cleanup_interrupt TERM INT\nbatch_worker_group() {\n" + supervisor + "\n" + program,
                encoding="utf-8",
            )
            result = subprocess.run(
                ["bash", str(script)], cwd=root, input="", text=True, capture_output=True, timeout=16,
                env={
                    **os.environ,
                    "BUILD_MODE": "IMAGE", "ROUTERFW_JOBS": "1",
                    "ROUTERFW_IB_TIMEOUT_SECONDS": str(timeout_seconds),
                    "L_IB_BATCH_INVALID_TIMEOUT": "invalid timeout",
                    "L_IB_BATCH_TIMED_OUT": "timed out",
                    "L_QUEUE_ACTIVE": "Building", "L_QUEUE_PENDING": "Waiting to start",
                    "L_LOG_OK_IN": "OK %s %s", "L_LOG_FAIL_IN": "FAIL %s %s",
                },
            )
            paths = list(root.glob("firmware_output/.build_logs/*/*.log"))
            logs = {p.stem: p.read_text(encoding="utf-8") for p in paths}
            return result, logs

    def test_hung_worker_and_its_process_group_stop_and_refill_slot(self):
        result, logs = self.run_queue(r'''
profiles=(stalled.conf next.conf)
build_routine() {
    [[ "$ROUTERFW_BATCH_IB" == 1 ]] || return 99
    if IFS= read -r line; then return 99; fi
    if [[ "$1" == stalled.conf ]]; then
        trap 'printf "%s\n" worker-term; exit 143' TERM
        bash -c 'trap "echo descendant-term; exit 0" TERM; while :; do sleep 0.1; done' &
        wait "$!"
    else
        printf '%s\n' next-build
    fi
}
run_build_all 0
''', 1)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("[TIMEOUT] stalled", result.stdout)
        self.assertIn("stalled (124)", result.stdout)
        self.assertIn("worker-term", logs["stalled"])
        self.assertIn("descendant-term", logs["stalled"])
        self.assertIn("next-build", logs["next"])

    def test_queue_prints_complete_lists_on_state_changes_and_names_logs(self):
        result, logs = self.run_queue(r'''
profiles=(first.conf pending_profile_with_a_very_long_identifier_1.conf pending_profile_with_a_very_long_identifier_2.conf)
build_routine() {
    printf '%s\n' "$1"
    if [[ "$1" == first.conf ]]; then sleep 0.7; return 7; fi
    return 0
}
run_build_all 0
''', 8)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        first = "pending_profile_with_a_very_long_identifier_1"
        second = "pending_profile_with_a_very_long_identifier_2"
        rows = [line.rstrip() for line in result.stdout.splitlines()
                if line.startswith(("Building (", "Waiting to start ("))]
        self.assertEqual(rows, [
            "Building (1): first", f"Waiting to start (2): {first} {second}",
            f"Building (1): {first}", f"Waiting to start (1): {second}",
            f"Building (1): {second}", "Waiting to start (0):",
            "Building (0):", "Waiting to start (0):",
        ])
        self.assertIn("first (7)", result.stdout)
        self.assertEqual(set(logs), {"first", first, second})
        self.assertRegex(result.stdout, r"\.build_logs/[0-9]{8}-[0-9]{6}-sh-[A-Za-z0-9]{8}/first\.log")

    def test_interactive_queue_builds_every_discovered_profile_exactly_once(self):
        self.assert_discovered_queue([f"fixture_{i}" for i in range(1, 8)])

    def assert_discovered_queue(self, names):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative in ("_Builder.sh", "system/version.env", "system/lang/en.env",
                             "system/lang/cli.en.env"):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            profiles = root / "profiles"
            profiles.mkdir()
            for name in reversed(names):
                (profiles / f"{name}.conf").write_text(
                    'IMAGEBUILDER_URL="https://example.invalid/fixture.tar.zst"\n'
                    'SRC_ARCH="aarch64_generic"\n',
                    encoding="utf-8",
                )
            compose_log = root / "compose.log"
            runtime = root / "docker"
            runtime.write_text(r"""#!/bin/sh
project=
while [ "$#" -gt 0 ]; do
    case "$1" in
        -p) project="$2"; shift ;;
        up) printf '%s\n' "$project" >> compose.log; exit 0 ;;
    esac
    shift
done
""", encoding="utf-8")
            runtime.chmod(0o700)
            env = {
                **os.environ,
                "ROUTERFW_TEST_MODE": "1", "ROUTERFW_RUNTIME": "docker",
                "ROUTERFW_NO_CLS": "1", "NO_COLOR": "1", "ROUTERFW_JOBS": "6",
                "PATH": str(root) + os.pathsep + os.environ["PATH"],
            }
            for key in ("ROUTERFW_TEST_BUILD_STATUS", "ROUTERFW_TEST_COMPOSE_BASE",
                        "ROUTERFW_TEST_COMPOSE_LOG"):
                env.pop(key, None)
            result = subprocess.run(
                ["bash", "./_Builder.sh", "--lang=EN"], cwd=root,
                input="A\n\n0\n\n", text=True, capture_output=True, timeout=16, env=env,
            )
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            logs = list(root.glob("firmware_output/.build_logs/*/*.log"))
            self.assertCountEqual([p.name for p in logs], [f"{name}.log" for name in names], output)
            self.assertNotIn("[FAIL]", output)
            self.assertIn(f"Building (6): {' '.join(names[:6])}", output)
            waiting = names[6:]
            self.assertIn(f"Waiting to start ({len(waiting)}): {' '.join(waiting)}", output)
            starts = compose_log.read_text().splitlines()
            self.assertCountEqual(starts, [f"build_{name}" for name in names])

    def test_invalid_deadline_fails_before_launch(self):
        result, logs = self.run_queue("profiles=(no.conf)\nbuild_routine() { echo unexpected; }\nrun_build_all 0", "0")
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid timeout", result.stderr)
        self.assertFalse(logs)
