"""Offline launcher checks for flat, live logs from single Compose builds."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PS = shutil.which("powershell") or shutil.which("pwsh")
BASH = shutil.which("bash")
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class SingleLogWiringTests(unittest.TestCase):
    def test_batch_menu_and_cli_share_single_logger_and_skip_bulk(self):
        bat = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        inline = bat.split("\n:BUILD_ROUTINE_INLINE\n", 1)[1].split("\n:SELECT_LANGUAGE_DICTIONARY\n", 1)[0]
        self.assertIn("if defined ROUTERFW_QUEUE_CHILD", inline)
        self.assertIn("if defined ROUTERFW_BATCH_BAT", inline)
        self.assertIn("call :RUN_COMPOSE_SINGLE", inline)
        window = bat.split("\n:CHILD_BUILD_WINDOW\n", 1)[1].split("\n:SOURCE_POST_BUILD\n", 1)[0]
        self.assertIn("call :RUN_COMPOSE_SINGLE -p %PROJ_NAME% up", window)
        self.assertIn("call :RUN_COMPOSE -p %PROJ_NAME% run --rm -it", window)
        self.assertIn('build_queue.ps1" -SingleBuild', bat)
        self.assertIn("--exit-code-from !SERVICE_NAME! !SERVICE_NAME!", inline)
        self.assertIn("--exit-code-from %SERVICE_NAME% %SERVICE_NAME%", window)

    def test_cudy_ships_portable_imagebuilder_url(self):
        profile = (ROOT / "profiles/cudy_tr3000_256mb_v1_25124_ow_full.conf").read_text(encoding="utf-8")
        active = re.findall(r'^IMAGEBUILDER_URL="([^"]+)"$', profile, re.MULTILINE)
        self.assertEqual(len(active), 1)
        self.assertTrue(active[0].startswith("https://downloads.openwrt.org/releases/25.12.4/"))
        self.assertIn('#IMAGEBUILDER_URL="firmware_output/sourcebuilder/', profile)


@unittest.skipIf(os.name == "nt" or not BASH, "exercises the native SH launcher")
class ShellSingleLogTests(unittest.TestCase):
    def test_cli_build_logs_both_streams_and_preserves_nonzero_status(self):
        with tempfile.TemporaryDirectory(prefix="routerfw log ") as directory:
            root = Path(directory)
            shutil.copy2(ROOT / "_Builder.sh", root)
            (root / "system/lang").mkdir(parents=True)
            shutil.copy2(ROOT / "system/lang/en.env", root / "system/lang")
            shutil.copy2(ROOT / "system/version.env", root / "system")
            (root / "profiles").mkdir()
            (root / "profiles/demo.conf").write_text(
                'IMAGEBUILDER_URL="fixture.tar.zst"\nSRC_REPO="fixture"\nSRC_BRANCH="v1"\n',
                encoding="utf-8",
            )
            fake = root / "docker"
            fake.write_text(
                "#!/bin/sh\n"
                "is_up=0; report=; previous=; service=\n"
                "for arg do\n"
                '  [ "$arg" != up ] || is_up=1\n'
                '  [ "$previous" != --exit-code-from ] || report=$arg\n'
                '  previous=$arg; service=$arg\n'
                "done\n"
                'if [ "$is_up" = 1 ]; then\n'
                "  printf 'image status — тест\\n'\n"
                "  printf 'stderr marker\\n' >&2\n"
                '  [ -n "$report" ] && [ "$report" = "$service" ] || exit 0\n'
                '  exit "$FIXTURE_RESULT"\n'
                "fi\nexit 0\n",
                encoding="utf-8",
            )
            fake.chmod(0o700)
            # У фиктивного контейнера нет UI-паузы. Проверяем запрос настоящего
            # лаунчера, не ждём шесть секунд в тесте передачи stdout/stderr.
            pause = root / "sleep"
            pause.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FIXTURE_PAUSES"\n', encoding="utf-8")
            pause.chmod(0o700)
            pause_log = root / "pauses.log"
            log_root = root / "firmware_output/.build_logs"
            for i, (mode, marker, status) in enumerate(
                (("ib", "ib", 0), ("src", "sb", 7), ("ib", "ib", 0)), start=1,
            ):
                before = set(log_root.glob("*"))
                result = subprocess.run(
                    [BASH, "_Builder.sh", "--lang=EN", mode, "build", "demo"], cwd=root,
                    env={**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"],
                         "ROUTERFW_TEST_MODE": "1", "FIXTURE_RESULT": str(status), "TERM": "dumb",
                         "FIXTURE_PAUSES": str(pause_log)},
                    capture_output=True, timeout=30, text=True,
                )
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertEqual(pause_log.read_text(encoding="utf-8").splitlines(), ["2"] * i)
                output = ANSI.sub("", result.stdout)
                self.assertIn("image status — тест", output)
                self.assertIn("stderr marker", output)
                new = set(log_root.iterdir()) - before
                self.assertEqual(len(new), 1)
                log = new.pop()
                self.assertTrue(log.is_file())
                self.assertRegex(log.name, rf"^\d{{8}}-\d{{6}}-sh-{marker}-demo-\w{{8}}\.log$")
                self.assertIn(log.name, output)
                self.assertEqual(log.read_text(encoding="utf-8"), "image status — тест\nstderr marker\n")


@unittest.skipUnless(PS, "requires PowerShell")
class PowerShellSingleLogTests(unittest.TestCase):
    def test_windows_logger_stream_and_exit_with_real_child_process(self):
        with tempfile.TemporaryDirectory(prefix="routerfw log ") as directory:
            root = Path(directory)
            script = root / "fixture.ps1"
            script.write_text(
                r"""
param([string]$Helper, [string]$Root)
. $Helper -LibraryOnly
$env:CONTAINER_EXE = 'podman'
$env:COMPOSE_IS_PLUGIN = '0'
$env:COMPOSE_EXE = 'podman-compose'
$env:PROJ_NAME = 'srcbuild_demo'
$env:SERVICE_NAME = 'builder-src-openwrt'
$env:ROUTERFW_SINGLE_COMPOSE_BASE = 'system/docker-compose-src.yaml'
$env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE = 'system/podman-compose-src.yaml'
$env:L_LOG_HEAD_FILE = 'LOG FILE'
$info = New-RouterFWSingleBuildProcess $Root
if ($info.Arguments -cne '/d /v:off /s /c "podman-compose -f system/docker-compose-src.yaml -f system/podman-compose-src.yaml -p srcbuild_demo up --build --force-recreate --remove-orphans --exit-code-from builder-src-openwrt builder-src-openwrt 2>&1"') {
    throw $info.Arguments
}
foreach ($runtime in @('docker', 'podman')) {
    $env:CONTAINER_EXE = $runtime
    $env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE = if ($runtime -eq 'podman') { 'system/podman-compose-src.yaml' } else { '' }
    foreach ($isPlugin in @('0', '1')) {
        $env:COMPOSE_IS_PLUGIN = $isPlugin
        $env:COMPOSE_EXE = $runtime + '-compose'
        $check = New-RouterFWSingleBuildProcess $Root
        if ($check.Arguments -cnotlike '*--exit-code-from builder-src-openwrt builder-src-openwrt 2>&1"') {
            throw $check.Arguments
        }
    }
}
$env:CONTAINER_EXE = 'docker'
$env:COMPOSE_IS_PLUGIN = '1'
$env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE = ''
$env:NO_COLOR = ''
$info = New-RouterFWSingleBuildProcess $Root
if ($info.Arguments -cnotlike '*docker compose --ansi always -f system/docker-compose-src.yaml -p srcbuild_demo up*') {
    throw $info.Arguments
}
$env:NO_COLOR = '1'
$plain = New-RouterFWSingleBuildProcess $Root
if ($plain.Arguments -cnotlike '*docker compose --ansi never -f system/docker-compose-src.yaml -p srcbuild_demo up*') {
    throw $plain.Arguments
}
$env:NO_COLOR = ''
if ($env:OS -eq 'Windows_NT') {
    $info.Arguments = '/d /v:off /s /c "(echo stdout marker & echo stderr marker 1>&2 & exit /b 7) 2>&1"'
} else {
    $info.FileName = '/bin/sh'
    $info.Arguments = '-c "exec 2>&1; echo ''stdout marker ''; echo ''stderr marker  '' >&2; exit 7"'
}
exit (Invoke-RouterFWSingleBuildLog $info $Root 'demo' 'sb')
""",
                encoding="utf-8",
            )
            result = subprocess.run(
                [PS, "-NoProfile", "-File", str(script), str(ROOT / "system/build_queue.ps1"), str(root)],
                capture_output=True, timeout=25,
            )
            self.assertEqual(result.returncode, 7, result.stdout + result.stderr)
            entries = tuple((root / "firmware_output/.build_logs").iterdir())
            self.assertEqual(len(entries), 1)
            log = entries[0]
            self.assertRegex(log.name, r"^\d{8}-\d{6}-bat-sb-demo-[0-9a-f]{8}\.log$")
            data = log.read_bytes()
            # cmd.exe echo includes spaces before & and output redirections.
            # The POSIX fixture emits the same spaces: the logger must preserve them.
            self.assertEqual(data.splitlines(), [b"stdout marker ", b"stderr marker  "])
            self.assertIn(data, result.stdout)
