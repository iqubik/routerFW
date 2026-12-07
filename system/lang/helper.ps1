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
    param([string]$Key, [string]$Fallback, [object[]]$Values = @(), [switch]$TemplateFallback)
    if ($script:HelperMessages.ContainsKey($Key)) {
        $value = [string]$script:HelperMessages[$Key]
    } elseif ($TemplateFallback) {
        $value = $Fallback
    } else {
        return $Fallback
    }
    return [regex]::Replace($value, '@([1-9][0-9]*)@', {
        param($match)
        $index = 0
        if ([int]::TryParse($match.Groups[1].Value, [ref]$index) -and $index -le $Values.Count) {
            return [string]$Values[$index - 1]
        }
        return $match.Value
    })
}
# checksum:MD5=7d270478517cc8f33537d967dd5486f2