# file: tests/wait_batch_jobs.ps1
param(
    [Parameter(Mandatory = $true)][string]$TaskDir,
    [Parameter(Mandatory = $true)][ValidateRange(1, 2147483639)][int]$First,
    [Parameter(Mandatory = $true)][ValidateRange(1, 8)][int]$Count,
    [ValidateRange(0, 240000)][int]$TimeoutMs = 120000,
    [switch]$StopOwnedPhaseOnTimeout
)

$ErrorActionPreference = 'Stop'
# .done создаётся последним: до него ни код выхода, ни журнал воркера не считаем записанными.
$pending = [Collections.Generic.List[string]]::new()
for ($i = $First; $i -lt ($First + $Count); $i++) {
    $pending.Add([IO.Path]::Combine($TaskDir, "$i.done"))
}
$clock = [Diagnostics.Stopwatch]::StartNew()
while ($true) {
    for ($i = $pending.Count - 1; $i -ge 0; $i--) {
        if ([IO.File]::Exists($pending[$i])) { $pending.RemoveAt($i) }
    }
    if ($pending.Count -eq 0) { exit 0 }
    $remaining = $TimeoutMs - $clock.ElapsedMilliseconds
    if ($remaining -le 0) {
        $names = $pending | ForEach-Object { [IO.Path]::GetFileName($_) }
        [Console]::Error.WriteLine('[TESTGATE] Batch worker deadline; missing: ' + ($names -join ', '))
        if ($StopOwnedPhaseOnTimeout) {
            try {
                # Never terminate a process that merely reused the recorded PID.
                $receipt = Get-Content -LiteralPath (Join-Path $TaskDir 'worker.json') -Raw | ConvertFrom-Json
                $worker = Get-Process -Id ([int]$receipt.processId) -ErrorAction SilentlyContinue
                if ($worker -and $worker.StartTime.ToUniversalTime().Ticks.ToString() -ceq $receipt.started) {
                    & "$env:SystemRoot\System32\taskkill.exe" /pid $worker.Id /t /f
                }
            } catch {
                [Console]::Error.WriteLine($_.Exception.Message)
            }
        }
        exit 1
    }
    # Thread.Sleep не зависит от того, перенаправлен ли stdin в TestGate.
    [Threading.Thread]::Sleep([int][Math]::Min(50, $remaining))
}
