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


class RuntimeStartupDiagnostics(unittest.TestCase):
    def assert_diagnostic_matrix(self, invoke):
        for runtime, docker_ok, podman_ok, installed, expected, rc in (
            ("auto", False, False, True, ["neither", "docker cause", "podman cause"], 1),
            ("auto", False, False, False, ["neither", "docker cause", "podman absent"], 1),
            ("docker", False, False, True, ["docker cause"], 1),
            ("podman", False, False, True, ["podman cause"], 1),
            ("auto", True, False, True, ["selected=docker"], 0),
            ("auto", False, True, True, ["selected=podman"], 0),
            ("auto", True, True, True, ["selected=docker"], 0),
        ):
            with self.subTest(runtime=runtime, docker_ok=docker_ok, podman_ok=podman_ok, installed=installed):
                result = invoke(runtime, docker_ok, podman_ok, installed)
                self.assertEqual(result.returncode, rc, result.stdout + result.stderr)
                markers = ["neither", "docker cause", "podman cause", "podman absent", "selected=docker", "selected=podman"]
                self.assertEqual([x for x in markers if x in result.stdout], expected, result.stdout)

    @unittest.skipIf(os.name == "nt" or not BASH, "requires native Bash")
    def test_shell_runtime_diagnostics(self):
        launcher = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        helpers = launcher[launcher.index("print_runtime_errors() {"):launcher.index("fix_output_ownership() {")]
        mock = r'''
RUNTIME_EXPLICIT=1
L_ERR_RUNTIME_AUTO=neither
try_runtime_candidate() {
    RUNTIME_ERROR_MESSAGE_1=
    RUNTIME_ERROR_MESSAGE_2=
    RUNTIME_ERROR_MESSAGE_3=
    if [[ "$1" == docker && "$DOCKER_OK" == 0 ]]; then
        RUNTIME_ERROR_MESSAGE_1="docker cause"
        return 1
    fi
    if [[ "$1" == podman && "$PODMAN_OK" == 0 ]]; then
        if [[ "$PODMAN_INSTALLED" == 1 ]]; then RUNTIME_ERROR_MESSAGE_1="podman cause"
        else RUNTIME_ERROR_MESSAGE_1="podman absent"; fi
        return 1
    fi
    CONTAINER_RUNTIME=$1
}
'''
        self.assert_diagnostic_matrix(lambda runtime, docker, podman, installed: subprocess.run(
            [BASH, "-c", helpers + mock + '\nresolve_runtime && printf "selected=%s\\n" "$CONTAINER_RUNTIME"'],
            env=self.fixture_env(runtime, docker, podman, installed), text=True, capture_output=True, timeout=5,
        ))

    @unittest.skipIf(os.name == "nt" or not BASH, "requires native Bash")
    def test_windows_podman_wrapper_requires_real_provider(self):
        launcher = (ROOT / "_Builder.sh").read_text(encoding="utf-8")
        provider = launcher[launcher.index("configure_windows_podman_provider() {"):
                            launcher.index("runtime_probe() {")]
        script = r"""
CONTAINER_RUNTIME=podman
DOCKER_WINDOWS_BRIDGE=1
COMPOSE_CMD=("$1")
[[ "$1" != podman.exe ]] || COMPOSE_CMD+=(compose)
runtime_probe_command() {
    [[ "$1" == "${COMPOSE_CMD[0]}" && "${@: -1}" == --version ]] || return 5
    printf '%s\r\n' "$VERSION"
    return "$RC"
}
configure_windows_podman_provider
printf '%s %s\n' "$WINDOWS_PODMAN_QUEUE_PROVIDER" "$PODMAN_WINDOWS_DOCKERFILE_FIX"
"""
        cases = [
            ("podman.exe", "podman-compose version 1.6.0\npodman version 6.2.0", "0", "1 1"),
            ("podman.exe", "podman-compose version 1.5.0", "0", "1 0"),
            ("podman.exe", "Docker Compose version v5.8.1", "0", "0 0"),
            ("podman.exe", "podman-compose version 1.6.0", "17", "0 0"),
            ("podman.exe", "podman-compose version 1.6.0\npodman-compose version 1.5.0", "0", "0 0"),
            ("podman-compose.exe", "podman-compose version 1.6.0", "0", "1 1"),
            ("podman-compose.exe", "podman-compose version 1.6.0", "17", "0 0"),
        ]
        for client, version, rc, expected in cases:
            with self.subTest(client=client, version=version, rc=rc):
                result = subprocess.run([BASH, "-c", provider + script, "fixture", client],
                                        env=dict(os.environ, VERSION=version, RC=rc),
                                        text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)

    @unittest.skipUnless(os.name == "nt", "requires native cmd.exe")
    def test_batch_runtime_diagnostics(self):
        launcher = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        helpers = launcher[launcher.index("\n:DETECT_RUNTIME\n"):launcher.index("\n:TRY_RUNTIME_DOCKER\n")]
        helpers = helpers.replace("where podman >nul 2>&1", 'call :MOCK_WHERE_PODMAN')
        fixture = r'''@echo off
setlocal EnableDelayedExpansion
set "RUNTIME_EXPLICIT=1"
set "L_ERR_RUNTIME_AUTO=neither"
set "L_ERR_PODMAN=podman absent"
call :DETECT_RUNTIME
if errorlevel 1 exit /b 1
echo selected=!CONTAINER_EXE!
exit /b 0
''' + helpers + r'''
:MOCK_WHERE_PODMAN
if "%PODMAN_INSTALLED%"=="1" exit /b 0
exit /b 1

:TRY_RUNTIME_DOCKER
set "RUNTIME_ERROR_MESSAGE_1=docker cause"
set "CONTAINER_EXE=docker"
if "%DOCKER_OK%"=="1" exit /b 0
exit /b 1

:TRY_RUNTIME_PODMAN
set "RUNTIME_ERROR_MESSAGE_1=podman cause"
set "CONTAINER_EXE=podman"
if "%PODMAN_OK%"=="1" exit /b 0
exit /b 1
'''
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "runtime-fixture.bat"
            script.write_bytes(fixture.replace("\n", "\r\n").encode("utf-8"))
            self.assert_diagnostic_matrix(lambda runtime, docker, podman, installed: subprocess.run(
                ["cmd.exe", "/d", "/c", "call", "runtime-fixture.bat"], cwd=folder,
                env=self.fixture_env(runtime, docker, podman, installed), text=True, capture_output=True, timeout=5,
            ))

    @staticmethod
    def fixture_env(runtime, docker, podman, installed):
        env = dict(os.environ, ROUTERFW_RUNTIME=runtime, DOCKER_OK=str(int(docker)),
                   PODMAN_OK=str(int(podman)), PODMAN_INSTALLED=str(int(installed)))
        env.pop("ROUTERFW_TEST_MODE", None)
        return env
