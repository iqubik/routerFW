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
        packer = (ROOT / "_packer.bat").read_text(encoding="utf-8-sig")
        self.assertEqual(packer.count('call :ADD_FILE "system/build_queue.ps1"'), 1)
        for locale in ("en", "ru", "fa", "zh"):
            catalog = (ROOT / f"system/lang/{locale}.env").read_text(encoding="utf-8-sig")
            self.assertRegex(catalog, r"(?m)^L_QUEUE_ACTIVE=.+$")
            self.assertRegex(catalog, r"(?m)^L_QUEUE_PENDING=.+$")


@unittest.skipUnless(PS, "requires PowerShell")
class QueueRuntimeTests(unittest.TestCase):
    def test_six_slots_refill_out_of_order_on_failure_and_success(self):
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
$profiles = (1..9 | ForEach-Object {"p$_"})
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
if (($script:launched -join ',') -ne ($profiles -join ',') -or $script:finished.Count -ne 9) { throw 'profile lost' }
if ($script:finished -notcontains 'p2=7' -or $script:finished -notcontains 'p9=0') { throw 'result lost' }
if ($Limit -eq 6 -and ($script:j7 -ne 1 -or $script:j7 -ge $script:j1)) { throw 'no prompt refill' }
''', encoding="utf-8")
            for limit in (2, 6):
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
Write-RouterFWQueueLine (Format-RouterFWQueueList '{C_VAL}Building{C_RST}' @('cmcc_rax3000m_25120_ow_full.conf', 'radxa_rock_5t_25122_ow_full.conf')) Cyan
Write-RouterFWQueueLine (Format-RouterFWQueueList 'Waiting' @()) Yellow
''', encoding="utf-8")
            result = subprocess.run(
                [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixture), str(SCHEDULER)],
                capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))
            self.assertEqual(result.stdout.decode().splitlines(), [
                "Building (2): cmcc_rax3000m_25120_ow_full, radxa_rock_5t_25122_ow_full",
                "Waiting (0): -",
            ])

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

    def test_rejects_bad_limit_before_launching_anything(self):
        import os
        for limit in ("0", "7", "bad"):
            with self.subTest(limit=limit):
                result = subprocess.run(
                    [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCHEDULER)],
                    env=os.environ | {"ROUTERFW_JOBS": limit, "L_INVALID_JOBS": "Invalid limit:"},
                    capture_output=True, timeout=15,
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Invalid limit:", result.stderr)
