# Non-executable UTF-8 data reader for user-facing helper messages.
$script:HelperMessages = @{}

function Initialize-HelperMessages {
    param([string]$Language)
    $script:HelperMessages = @{}
    if ($Language -notin @('RU', 'EN', 'FA', 'ZH')) { $Language = 'EN' }
    $path = Join-Path $PSScriptRoot ('helper.' + $Language.ToLowerInvariant() + '.env')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "[i18n] $path" }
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
    param([string]$Key, [object[]]$Values = @())
    if (-not $script:HelperMessages.ContainsKey($Key)) { throw "[i18n:$Key]" }
    $value = $script:HelperMessages[$Key]
    return [regex]::Replace($value, '@([1-9][0-9]*)@', {
        param($match)
        $index = 0
        if ([int]::TryParse($match.Groups[1].Value, [ref]$index) -and $index -le $Values.Count) {
            return [string]$Values[$index - 1]
        }
        return $match.Value
    })
}
# checksum:MD5=0f55b91b74df711cc9b473f27e77a03b