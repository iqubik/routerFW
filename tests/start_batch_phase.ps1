# TestGate starts only its own isolated worker and records its process identity.
param([Parameter(Mandatory = $true)][string]$TaskDir)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $TaskDir).FullName
$script = [IO.Path]::Combine($root, 'run.cmd')
$worker = Start-Process -FilePath $Env:ComSpec -ArgumentList ('/d /s /c ""' + $script + '""') -WindowStyle Hidden -PassThru
$receipt = @{ processId = $worker.Id; started = $worker.StartTime.ToUniversalTime().Ticks.ToString() }
[IO.File]::WriteAllText([IO.Path]::Combine($root, 'worker.json'), ($receipt | ConvertTo-Json -Compress))
