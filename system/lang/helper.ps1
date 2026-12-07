# Non-executable UTF-8 data reader for user-facing helper messages.
$script:HelperMessages = @{}

function Initialize-HelperMessages {
    param([string]$Language)
    $script:HelperMessages = @{}
    if ($Language -notin @('FA', 'ZH')) { return }
    $path = Join-Path $PSScriptRoot ('helper.' + $Language.ToLowerInvariant() + '.env')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return }
    foreach ($line in [IO.File]::ReadAllLines($path, [Text.Encoding]::UTF8)) {
        $at = $line.IndexOf('=')
        if ($at -le 0) { continue }
        $key = $line.Substring(0, $at)
        if ($key -cmatch '^[A-Za-z_][A-Za-z0-9_]*$') {
            $script:HelperMessages[$key] = $line.Substring($at + 1)
        }
    }
}

function Get-HelperText {
    param([string]$Key, [string]$Fallback, [object[]]$Values = @())
    if (-not $script:HelperMessages.ContainsKey($Key)) { return $Fallback }
    $value = [string]$script:HelperMessages[$Key]
    for ($i = 0; $i -lt $Values.Count; $i++) {
        $value = $value.Replace('@' + ($i + 1) + '@', [string]$Values[$i])
    }
    return $value
}
# checksum:MD5=3f2e4c916e0e5afd5d0a43a43531eb79