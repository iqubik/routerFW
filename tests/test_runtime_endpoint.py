"""Endpoint selection checks using fake Docker calls; no daemon is contacted."""

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")


@unittest.skipIf(os.name == "nt" or not BASH, "Linux/WSL Bash config semantics")
class RuntimeEndpointTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="routerfw-runtime-endpoint-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        builder = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        self.helpers = self.root / "runtime_helpers.sh"
        start = builder.index("\nprepare_docker_config() {")
        end = builder.index("\ntry_runtime_candidate() {", start)
        self.helpers.write_text(builder[start:end], encoding="utf-8")
        self.original = self.root / "explicit Docker config"
        self.original.mkdir()
        (self.original / "contexts/meta/a").mkdir(parents=True)
        (self.original / "contexts/tls/a/docker").mkdir(parents=True)
        (self.original / "cli-plugins").mkdir()
        for name in ("ca.pem", "cert.pem", "key.pem"):
            (self.original / name).write_text("direct TLS fixture", encoding="utf-8")
        (self.original / "contexts/meta/a/meta.json").write_text("metadata", encoding="utf-8")
        (self.original / "contexts/tls/a/docker/ca.pem").write_text("fixture", encoding="utf-8")
        (self.original / "config.json").write_text(
            json.dumps({"auths": {"sensitive": "never-printed"}, "credHelpers": {"x": "y"},
                        "CredsStore": "secret", "currentContext": "untouched-private-context"}),
            encoding="utf-8",
        )

    def run_configure(self, *, changed=False, bridge=False, selector=""):
        env = os.environ | {"DOCKER_CONFIG": str(self.original), "TMPDIR": str(self.root),
                            "TEST_HELPERS": str(self.helpers), "ORIGINAL_CONFIG": str(self.original),
                            "TEST_CHANGED": str(int(changed)), "DOCKER_WINDOWS_BRIDGE": str(int(bridge)),
                            "DOCKER_CONTEXT": selector}
        env.pop("DOCKER_HOST", None)
        env.pop("DOCKER_CERT_PATH", None)
        return subprocess.run(
            [BASH, "-c", """
source "$TEST_HELPERS"
CONTAINER_CMD=(docker)
runtime_probe() { return 0; }
runtime_probe_command() {
    [[ "$2" == info && "$3" == --format ]] || return 1
    if [[ "$TEST_CHANGED" == 1 && "$DOCKER_CONFIG" != "$ORIGINAL_CONFIG" ]]; then
        printf '%s\\n' daemon-222
    else
        printf '%s\\n' daemon-111
    fi
}
configure_selected_docker || exit $?
printf 'temp=%s\\n' "${DOCKER_CONFIG_DIR:-}"
printf 'selected=%s\\n' "$DOCKER_CONFIG"
"""],
            env=env, capture_output=True, timeout=15, text=True,
        )

    def test_explicit_config_retains_context_tls_and_plugins_but_not_credentials(self):
        before = (self.original / "config.json").read_bytes()
        result = self.run_configure(selector="untouched-private-context")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("client=docker daemon_id=daemon-111 selector=DOCKER_CONTEXT", result.stdout)
        self.assertNotIn("untouched-private-context", result.stdout + result.stderr)
        self.assertNotIn("never-printed", result.stdout + result.stderr)
        active = Path(next(line[5:] for line in result.stdout.splitlines() if line.startswith("temp=")))
        self.assertNotEqual(active, self.original)
        self.assertEqual(json.loads((active / "config.json").read_text()),
                         {"currentContext": "untouched-private-context"})
        self.assertTrue((active / "contexts/meta/a/meta.json").is_file())
        self.assertTrue((active / "contexts/tls/a/docker/ca.pem").is_file())
        self.assertTrue((active / "cli-plugins").is_dir())
        for name in ("ca.pem", "cert.pem", "key.pem"):
            self.assertTrue((active / name).is_symlink())
            self.assertEqual((active / name).resolve(), self.original / name)
        self.assertEqual(stat.S_IMODE((active / "config.json").stat().st_mode), 0o600)
        self.assertEqual((self.original / "config.json").read_bytes(), before)

    def test_known_daemon_switch_fails_closed(self):
        result = self.run_configure(changed=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("error=docker-daemon-changed", result.stderr)
        self.assertNotIn("daemon-222", result.stdout + result.stderr)

    def test_windows_bridge_keeps_its_original_config(self):
        result = self.run_configure(bridge=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("client=docker.exe daemon_id=daemon-111 selector=windows-client", result.stdout)
        self.assertIn(f"selected={self.original}", result.stdout)
        self.assertFalse(list(self.root.glob("routerfw-docker.*")))

    def test_unparseable_config_does_not_fall_back_to_default(self):
        (self.original / "config.json").write_text("{malformed", encoding="utf-8")
        result = self.run_configure()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("error=docker-config", result.stderr)
        self.assertNotIn(str(self.original), result.stdout + result.stderr)
