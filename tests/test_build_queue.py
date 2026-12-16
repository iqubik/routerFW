"""Exercise the Windows scheduler with simulated builds, not a container engine."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import temp_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
PS = shutil.which("powershell") or shutil.which("pwsh")
SCHEDULER = ROOT / "system/build_queue.ps1"


class QueueWiringTests(unittest.TestCase):
    def test_bulk_workers_have_no_window_marker_or_prompt(self):
        bat = (ROOT / "_Builder.bat").read_text(encoding="utf-8-sig")
        dispatch = bat.split("\n:BUILD_ALL\n", 1)[1].split("\n:SWITCH_MODE\n", 1)[0]
        self.assertIn('if not defined CLI_CMD (', dispatch)
        self.assertIn(r'-File "system\build_queue.ps1"', dispatch)
        self.assertIn('call :BUILD_ROUTINE "!CURRENT_CONF!"', dispatch)
        self.assertLess(dispatch.index('=="SOURCE"'), dispatch.index('build_queue.ps1'))
        worker = bat.split("\n:QUEUED_BUILD\n", 1)[1].split("\n:CHILD_BUILD_WINDOW\n", 1)[0]
        self.assertIn('call :BUILD_ROUTINE', worker)
        self.assertIn('exit /b !QUEUE_BUILD_RC!', worker)
        self.assertNotIn('pause', worker.casefold())
        self.assertNotIn('ROUTERFW_QUEUE_RESULT', bat)
        scanner = bat.split('if defined ROUTERFW_BATCH_BAT (', 1)[1]
        self.assertIn('-CheckOnly <nul', scanner)
        script = SCHEDULER.read_text(encoding="utf-8-sig")
        main = script.rsplit("$prepareFailures = @{}", 1)[1]
        self.assertLess(main.index("$batchTimer ="), main.index("Initialize-RouterFWQueueImages"))
        self.assertLess(main.index("Initialize-RouterFWQueueImages"), main.index("Invoke-RouterFWBuildQueue"))
        packer = (ROOT / "_packer.bat").read_text(encoding="utf-8-sig")
        self.assertEqual(packer.count('call :ADD_FILE "system/build_queue.ps1"'), 1)
        for locale in ("en", "ru", "fa", "zh"):
            catalog = (ROOT / f"system/lang/{locale}.env").read_text(encoding="utf-8-sig")
            self.assertRegex(catalog, r"(?m)^L_QUEUE_ACTIVE=.+$")
            self.assertRegex(catalog, r"(?m)^L_QUEUE_PENDING=.+$")
            self.assertRegex(catalog, r"(?m)^L_BUILD_QUEUE_TITLE=.+$")
            self.assertRegex(catalog, r"(?m)^L_BUILD_LOG_INDEX=.+$")
            for key in ("TITLE", "PROFILES", "ELAPSED", "LOGS", "OK", "FAIL", "INCOMPLETE", "EXIT"):
                self.assertRegex(catalog, rf"(?m)^L_BUILD_SUMMARY_{key}=.+$")


@unittest.skipUnless(PS, "requires PowerShell")
class QueueRuntimeTests(unittest.TestCase):
    def test_prepared_image_key_works_without_powershell_hash_module(self):
        import hashlib

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            recipe, ssl = root / "Dockerfile", root / "openssl.cnf"
            recipe.write_bytes(b"FROM scratch\r\n")
            ssl.write_bytes(b"[test]\nvalue=1\n")
            fixture = root / "image-key.ps1"
            fixture.write_text(
                "param($Scheduler,$Recipe,$Ssl)\n"
                "$PSModuleAutoLoadingPreference = 'None'\n"
                ". $Scheduler -LibraryOnly\n"
                "function Get-FileHash { throw 'The hashing module is unavailable' }\n"
                "Get-RouterFWPreparedImageKey $Recipe $Ssl\n",
                encoding="utf-8",
            )
            parts = (hashlib.sha256(path.read_bytes()).hexdigest() for path in (recipe, ssl))
            expected = hashlib.sha256("".join(parts).encode("ascii")).hexdigest()
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture),
                 str(SCHEDULER), str(recipe), str(ssl)],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertEqual(result.stdout.strip().decode("ascii"), expected)

    def test_prepared_images_print_only_relative_log_names(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "system").mkdir()
            (root / "profiles").mkdir()
            (root / "system/dockerfile").write_text("FROM scratch", encoding="ascii")
            (root / "system/openssl.cnf").write_text("ssl", encoding="ascii")
            (root / "profiles/fixture.conf").write_text(
                "IMAGEBUILDER_URL=https://example.invalid/24.10/ib", encoding="ascii",
            )
            fixture = root / "prepare.ps1"
            fixture.write_text(
                r"""param($Scheduler,$Root)
. $Scheduler -LibraryOnly
$script:cached = $false
function docker {
    $global:LASTEXITCODE = if ($args[0] -eq 'build' -or $script:cached) { 0 } else { 1 }
}
foreach ($run in @('cold','warm')) {
    $log = Join-Path $Root "firmware_output/.build_logs/$run"
    $override = Initialize-RouterFWQueueImages $Root @('fixture.conf') $log docker
    if ($override -ne (Join-Path $log 'prepared-images.yaml')) { throw 'Incorrect override' }
    $script:cached = $true
}
""", encoding="ascii",
            )
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture),
                 str(SCHEDULER), folder],
                capture_output=True, timeout=15, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("[BUILD] builder-openwrt | prepare-modern.txt", result.stdout)
            self.assertIn("[CACHE] builder-openwrt | prepare-modern.txt", result.stdout)
            self.assertNotIn(folder, result.stdout)

    def test_prepared_queue_keeps_other_variant_after_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "system").mkdir()
            (root / "profiles").mkdir()
            for name in ("dockerfile", "dockerfile.legacy", "openssl.cnf"):
                (root / "system" / name).write_text(name, encoding="ascii")
            for variant, version in (("modern", "24.10"), ("legacy", "19.07")):
                (root / "profiles" / (variant + ".conf")).write_text(
                    f"IMAGEBUILDER_URL=https://example.invalid/{version}/ib", encoding="ascii")
            fixture = root / "prepare.ps1"
            fixture.write_text(
                r"""param($Scheduler,$Root)
. $Scheduler -LibraryOnly
function docker {
    $global:LASTEXITCODE = if ($args[0] -eq 'build') { 37 } elseif ($args[2] -like '*-modern:*') { 0 } else { 1 }
}
$log = Join-Path $Root "logs"
$profiles = @('modern.conf', 'legacy.conf')
$failed = @{}
$override = Initialize-RouterFWQueueImages $Root $profiles $log docker $failed
if ($failed.Count -ne 1 -or $failed['legacy.conf'] -ne 37) { throw 'Wrong prepare failures' }
if ((Get-Content $override -Raw) -notmatch 'builder-openwrt' -or
    (Get-Content $override -Raw) -match 'builder-oldwrt') { throw 'Wrong override' }
if ((Get-Content (Join-Path $log 'legacy.log') -Raw) -notmatch 'prepare-legacy.txt') { throw 'Missing profile log' }
$result = Invoke-RouterFWBuildQueue $profiles 2 {
    param($profile)
    if ($profile -ne 'modern.conf') { throw 'Failed variant launched a worker' }
    [Console]::WriteLine('WORKER ' + $profile)
    return 0
} { return 0 } { param($profile, $status)
    if ($null -ne $status) { [Console]::WriteLine($profile + ': ' + $status) }
} -PrepareFailures $failed
if ($result -ne 1) { throw 'Expected overall queue failure' }
""", encoding="ascii")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER), folder],
                capture_output=True, timeout=15, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("WORKER modern.conf", result.stdout)
            self.assertIn("modern.conf: 0", result.stdout)
            self.assertIn("legacy.conf: 37", result.stdout)

    def test_windows_podman_compose_workaround_only_for_affected_provider(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "compose.ps1"
            fixture.write_text(
                r'''param([string]$Scheduler, [string]$Root)
. $Scheduler -LibraryOnly
$env:ComSpec = 'cmd.exe'
$env:PROJ_NAME = 'build_fixture'
$env:CONTAINER_EXE = 'podman'
$env:COMPOSE_IS_PLUGIN = '0'
$env:COMPOSE_EXE = 'podman-compose'
$env:ROUTERFW_PODMAN_WIN_BUILD_FILE = '1'
foreach ($case in @(
    @('builder-openwrt', 'docker-compose', 'dockerfile'),
    @('builder-oldwrt', 'docker-compose', 'dockerfile.legacy'),
    @('builder-src-openwrt', 'docker-compose-src', 'src.dockerfile'),
    @('builder-src-oldwrt', 'docker-compose-src', 'src.dockerfile.legacy')
)) {
    $env:SERVICE_NAME = $case[0]
    $env:ROUTERFW_SINGLE_COMPOSE_BASE = 'system/' + $case[1] + '.yaml'
    $env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE = 'system/' + ($case[1] -replace '^docker-', 'podman-') + '.yaml'
    $expected = '"--podman-build-args=-f system/' + $case[2] + '" -f '
    if (-not (New-RouterFWSingleBuildProcess $Root).Arguments.Contains($expected)) { throw 'Dockerfile argument missing' }
}
$env:ROUTERFW_PODMAN_WIN_BUILD_FILE = ''
if ((New-RouterFWSingleBuildProcess $Root).Arguments.Contains('--podman-build-args')) { throw 'unaffected provider modified' }
$env:ROUTERFW_PODMAN_WIN_BUILD_FILE = '1'
$env:COMPOSE_IS_PLUGIN = '1'
if ((New-RouterFWSingleBuildProcess $Root).Arguments.Contains('--podman-build-args')) { throw 'plugin modified' }
$env:CONTAINER_EXE = 'docker'
$env:ROUTERFW_SINGLE_COMPOSE_OVERRIDE = ''
if ((New-RouterFWSingleBuildProcess $Root).Arguments.Contains('--podman-build-args')) { throw 'Docker modified' }
''', encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER), folder],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))

    def test_queue_refills_out_of_order_with_up_to_22_slots(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "fixture.ps1"
            fixture.write_text(
                r'''
param([string]$Scheduler, [int]$Limit)
$ErrorActionPreference = 'Stop'
. $Scheduler -LibraryOnly
$script:tick = 0
$script:active = 0
$script:peak = 0
$script:j7 = -1
$script:j1 = -1
$script:launched = @()
$script:finished = @()
$script:states = @()
$total = [Math]::Max(9, $Limit + 3)
$profiles = (1..$total | ForEach-Object {"p$_"})
$start = {
    param($profile,$ordinal)
    $script:active++
    $script:peak = [Math]::Max($script:active,$script:peak)
    $script:launched += $profile
    if ($ordinal -eq 7) { $script:j7 = $script:tick }
    $duration = 9
    if ($ordinal -eq 2) { $duration = 1 }
    if ($ordinal -ge 7) { $duration = 2 }
    [pscustomobject]@{End = $script:tick + $duration; Id = $ordinal}
}
$read = {
    param($handle)
    if ($handle.End -gt $script:tick) { return $null }
    $script:active--
    if ($handle.Id -eq 1) { $script:j1 = $script:tick }
    if ($handle.Id -eq 2) { return 7 }
    return 0
}
$report = {
    param($profile,$status)
    if ($null -ne $status) { $script:finished += "$profile=$status" }
}
$state = {
    param($active,$pending)
    if (@($active).Count -gt $Limit -or @($active).Count + @($pending).Count -gt $profiles.Count) {
        throw 'wrong state counts'
    }
    $script:states += ($active -join ','), ($pending -join ',') -join '|'
}
$result = Invoke-RouterFWBuildQueue $profiles $Limit $start $read $report { $script:tick++ } -OnQueueState $state
$firstActive = $profiles[0..($Limit - 1)] -join ','
$firstPending = $profiles[$Limit..($profiles.Count - 1)] -join ','
if ($script:states[0] -cne "$firstActive|$firstPending" -or $script:states[-1] -cne '|') { throw 'missing queue state' }
if (($script:states | Select-Object -Unique).Count -ne $script:states.Count) { throw 'duplicate state' }
if ($Limit -eq 6 -and $script:states[1] -cne 'p1,p3,p4,p5,p6,p7|p8,p9') { throw 'refill not shown' }
if ($result -ne 1 -or $script:peak -ne $Limit -or $script:active -ne 0) { throw 'queue counters' }
if (($script:launched -join ',') -ne ($profiles -join ',') -or $script:finished.Count -ne $profiles.Count) { throw 'profile lost' }
if ($script:finished -notcontains 'p2=7' -or $script:finished -notcontains 'p9=0') { throw 'result lost' }
if ($Limit -eq 6 -and ($script:j7 -ne 1 -or $script:j7 -ge $script:j1)) { throw 'no prompt refill' }
''', encoding="utf-8")
            for limit in (2, 6, 22):
                with self.subTest(limit=limit):
                    result = subprocess.run(
                        [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER), str(limit)],
                        capture_output=True, timeout=30,
                    )
                    self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))

    def test_queue_lines_include_full_names_and_no_color_when_redirected(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "output.ps1"
            fixture.write_text(
                r'''param([string]$Scheduler)
. $Scheduler -LibraryOnly
$env:L_QUEUE_ACTIVE = 'Building'
$env:L_QUEUE_PENDING = 'Waiting'
Write-RouterFWQueuePanel @{ Live = $false; Lines = 0 } @('cmcc_rax3000m_25120_ow_full.conf', 'radxa_rock_5t_25122_ow_full.conf') @()
Get-RouterFWQueueRows 'Waiting' @('cmcc_rax3000m_25120_ow_full.conf', 'radxa_rock_5t_25122_ow_full.conf') 40
''', encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER)],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))
            self.assertEqual(result.stdout.decode().splitlines(), [
                "", "  " + "-" * 56,
                "  Building (2)", "    cmcc_rax3000m_25120_ow_full, radxa_rock_5t_25122_ow_full",
                "  Waiting (0)", "  Waiting (2)", "    cmcc_rax3000m_25120_ow_full", "    radxa_rock_5t_25122_ow_full",
            ])

    def test_menu_limit_reprompts_and_supports_default_cancel_and_eof(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "choose.ps1"
            fixture.write_text(
                r"""param([string]$Scheduler)
. $Scheduler -LibraryOnly
$env:L_BUILD_JOBS_PROMPT = 'Simultaneous builds'
$env:L_BUILD_JOBS_BACK = '0 = back'
$env:L_BUILD_JOBS_RETRY = 'Try again'
function Check-Choice($Inputs, $Expected) {
    $values = [Collections.Queue]::new()
    foreach ($value in $Inputs) { $values.Enqueue($value) }
    $read = { if ($values.Count) { return $values.Dequeue() } }
    $actual = Read-RouterFWQueueLimit '6' $read
    if ($actual -ne $Expected -or $values.Count) { throw "bad result: $actual" }
}
Check-Choice @('bad','-23','01',' 100 ') '100'
Check-Choice @('2147483648000000000000000') '2147483648000000000000000'
if ((Get-RouterFWEffectiveQueueLimit '2147483648000000000000000' 22) -ne 22 -or (Get-RouterFWEffectiveQueueLimit '100' 22) -ne 22 -or (Get-RouterFWEffectiveQueueLimit '2' 22) -ne 2) { throw 'effective limit overflow' }
Check-Choice @('') 6
Check-Choice @('0') 0
Check-Choice @() 0
""", encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER)],
                capture_output=True, timeout=15,
            )
            output = result.stdout.decode(errors="replace")
            self.assertEqual(result.returncode, 0, (output, result.stderr))
            self.assertIn("Simultaneous builds (0 = back) [6]:", output)
            self.assertEqual(output.count("Try again"), 3)

    def test_only_process_exit_releases_the_slot(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "status.ps1"
            fixture.write_text(
                r'''param([string]$Scheduler)
. $Scheduler -LibraryOnly
$process = [pscustomobject]@{ HasExited = $false; ExitCode = 7; Disposed = $false }
$process | Add-Member ScriptMethod Dispose { $this.Disposed = $true }
if ($null -ne (Read-RouterFWBuildStatus $process) -or $process.Disposed) { throw 'early completion' }
$process.HasExited = $true
if ((Read-RouterFWBuildStatus $process) -ne 7 -or -not $process.Disposed) { throw 'exit code lost' }
''', encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER)],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))

    @unittest.skipUnless(os.name == "nt", "requires native cmd.exe")
    def test_hidden_cmd_worker_gets_eof_and_saves_both_streams(self):
        with tempfile.TemporaryDirectory(prefix="routerfw ! & % ") as folder:
            root = Path(folder)
            (root / "_Builder.bat").write_bytes(
                b'@echo off\r\nif not "%~1"=="--queued-build" exit /b 91\r\n'
                b'set "answer="\r\nset /p "answer="\r\nif defined answer exit /b 92\r\n'
                b'echo PROFILE=%ROUTERFW_QUEUE_PROFILE%\r\necho STDERR_SENTINEL 1>&2\r\nexit /b 7\r\n'
            )
            fixture = root / "status.ps1"
            fixture.write_text(
                r'''param([string]$Scheduler, [string]$Folder)
. $Scheduler -LibraryOnly
$log = Join-Path $Folder 'build.log'
$process = Start-RouterFWQueuedBuild $Folder 'fixture.conf' $log
if (-not $process.WaitForExit(5000)) { $process.Kill(); throw 'worker did not exit' }
if ((Read-RouterFWBuildStatus $process) -ne 7) { throw 'exit code lost' }
$lines = [IO.File]::ReadAllText($log)
if ($lines -notmatch 'PROFILE=fixture.conf' -or $lines -notmatch 'STDERR_SENTINEL') { throw 'log incomplete' }
''', encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER), folder],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))

    @unittest.skipUnless(os.name == "nt", "requires native cmd.exe")
    def test_queue_entry_point_reports_mixed_results_and_retains_worker_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "system").mkdir()
            script = root / "system" / SCHEDULER.name
            shutil.copyfile(SCHEDULER, script)
            (root / "_Builder.bat").write_bytes(
                b'@echo off\r\nif not "%~1"=="--queued-build" exit /b 91\r\n'
                b'echo WORKER=%ROUTERFW_QUEUE_PROFILE%\r\n'
                b'if "%ROUTERFW_QUEUE_PROFILE%"=="fixture_bad.conf" exit /b 7\r\nexit /b 0\r\n'
            )
            env = os.environ | {
                "ROUTERFW_QUEUE_COUNT": "2", "ROUTERFW_JOBS": "1", "ROUTERFW_QUEUE_VERBOSE": "0",
                "L_QUEUE_ACTIVE": "Building", "L_QUEUE_PENDING": "Waiting",
                "L_BUILD_QUEUE_TITLE": "Parallel build | Image Builder", "L_BUILD_LOG_INDEX": "Log index",
                "profile[1]": "fixture_good.conf", "profile[2]": "fixture_bad.conf",
                "L_BUILD_SUMMARY_TITLE": "Parallel build summary", "L_BUILD_SUMMARY_PROFILES": "Profiles",
                "L_BUILD_SUMMARY_ELAPSED": "Elapsed", "L_BUILD_SUMMARY_LOGS": "Logs",
                "L_BUILD_SUMMARY_OK": "Succeeded", "L_BUILD_SUMMARY_FAIL": "Failed",
                "L_BUILD_SUMMARY_EXIT": "Exit code",
            }
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                env=env, capture_output=True, timeout=15,
            )
            output = result.stdout.decode(errors="replace")
            self.assertEqual(result.returncode, 1, (output, result.stderr))
            live, summary = output.split("=== Parallel build summary ===", 1)
            self.assertRegex(live, r"\[OK\] +\d\d:\d\d:\d\d  fixture_good")
            self.assertRegex(summary, r"Elapsed: \d\d:\d\d:\d\d")
            self.assertIn("Profiles: 2 | Succeeded: 1 | Failed: 1", summary)
            for screen in (live, summary):
                self.assertRegex(screen, r"Logs: firmware_output[\\/]\.build_logs[\\/]\d{8}-\d{6}-bat-")
                self.assertNotIn(str(root), screen)
            self.assertRegex(summary, r"\[FAIL\] +\d\d:\d\d:\d\d  fixture_bad \| Exit code: 7\n +fixture_bad\.log")
            self.assertIn("=== Parallel build | Image Builder ===", live)
            self.assertIn("Log index: profiles.tsv\n  " + "-" * 56 + "\n", live)
            self.assertNotIn("[OK]", summary)
            self.assertNotIn("[RUN]", live)
            self.assertIn("  Building (1)\n    fixture_good\n  Waiting (1)\n    fixture_bad", live)
            self.assertIn("  Building (1)\n    fixture_bad\n  Waiting (0)", live)
            self.assertRegex(live, r"\[2/2\] \[(?:OK|FAIL)\]")
            index, = root.glob("firmware_output/.build_logs/*/profiles.tsv")
            self.assertEqual(index.read_text(encoding="utf-8").splitlines(), ["profile\tlog"] + [
                f"{profile}\t{index.parent / (profile + '.log')}" for profile in ("fixture_good", "fixture_bad")
            ])
            self.assertNotIn("\x1b[", output)
            for profile in ("fixture_good", "fixture_bad"):
                log, = root.glob(f"firmware_output/.build_logs/*/{profile}.log")
                self.assertIn(f"WORKER={profile}.conf", log.read_text())

    def test_rejects_bad_limit_before_launching_anything(self):
        import os
        for limit in ("0", "-1", "1.5", "bad"):
            with self.subTest(limit=limit):
                result = subprocess.run(
                    [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCHEDULER)],
                    env=os.environ | {"ROUTERFW_JOBS": limit, "L_INVALID_JOBS": "Invalid limit:"},
                    capture_output=True, timeout=15,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Invalid limit:", result.stderr)
