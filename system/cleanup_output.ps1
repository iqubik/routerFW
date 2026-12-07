# Remove only the output selected by the full-reset dialogue.
param([switch]$CheckOnly)

$ErrorActionPreference = 'Stop'
try {
    $Mode = $env:CLEAN_RESET_MODE
    $Profile = $env:TARGET_PROFILE_ID
    $All = $env:CLEAN_TARGET_ALL -eq '1'
    if ($Mode -cnotin @('sourcebuilder', 'imagebuilder')) {
        throw 'INVALID_RESET_MODE'
    }
    if ($All -and $Profile -cne 'ALL') { throw 'INVALID_RESET_SCOPE' }
    if (-not $All -and ($Profile -cnotmatch '^[A-Za-z0-9._-]+$' -or
        $Profile.Contains('..') -or $Profile.EndsWith('.') -or
        $Profile -ieq 'ALL' -or $Profile -match '^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)')) {
        throw 'INVALID_RESET_PROFILE'
    }

    function Get-OutputItem([string]$Path) {
        try {
            Get-Item -LiteralPath $Path -Force -ErrorAction Stop
        } catch [System.Management.Automation.ItemNotFoundException] {
            # No output for this target is a successful no-op.
            return
        }
    }

    function Assert-NotReparse($Item) {
        if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw ('RESET_REPARSE_POINT: ' + $Item.FullName)
        }
    }

    function Assert-SafeTree($Item) {
        Assert-NotReparse $Item
        if ($Item.PSIsContainer) {
            foreach ($child in (Get-ChildItem -LiteralPath $Item.FullName -Force)) {
                Assert-SafeTree $child
            }
        }
    }

    $output = Join-Path (Split-Path -Parent $PSScriptRoot) 'firmware_output'
    $modeRoot = Join-Path $output $Mode
    foreach ($path in @($output, $modeRoot)) {
        $item = Get-OutputItem $path
        if ($null -eq $item) { exit 0 }
        Assert-NotReparse $item
        if (-not $item.PSIsContainer) { throw ('RESET_NOT_DIRECTORY: ' + $path) }
    }
    if ($All) {
        # The SH pattern mode/* keeps the mode directory and dot entries.
        $items = @(Get-ChildItem -LiteralPath $modeRoot -Force |
            Where-Object { -not $_.Name.StartsWith('.') })
    } else {
        $items = @(Get-OutputItem (Join-Path $modeRoot $Profile))
        if ($items.Count -and -not $items[0].PSIsContainer) {
            throw ('RESET_NOT_DIRECTORY: ' + $items[0].FullName)
        }
    }

    # Validate the entire selection before deleting any file.
    foreach ($item in $items) { Assert-SafeTree $item }
    if (-not $CheckOnly) {
        foreach ($item in $items) {
            Remove-Item -LiteralPath $item.FullName -Force -Recurse
        }
    }
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
# checksum:MD5=f00208bf94259514c9a5ab1319987493