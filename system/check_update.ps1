param(
    [Parameter(Mandatory=$true)][string]$Current,
    [string]$Cache,
    [switch]$Compare
)
$ErrorActionPreference = 'Stop'
$Stable = '^[vV]?(?<major>[0-9]{1,6})\.(?<minor>[0-9]{1,6})(\.(?<patch>[0-9]{1,6}))?$'
function Convert-StableVersion([string]$Tag) {
    $parts = [regex]::Match($Tag, $Stable)
    if (-not $parts.Success) { return }
    [version]::new(
        [int]$parts.Groups['major'].Value,
        [int]$parts.Groups['minor'].Value,
        [int]$parts.Groups['patch'].Value
    )
}
function Compare-Tags([string]$Json) {
    # GitHub отдаёт массив ссылок на теги, а не страницы релизов.
    if (-not $Installed -or $Json.TrimStart() -notlike '[[]*') { return 'unknown' }
    try { $refs = ConvertFrom-Json -InputObject $Json } catch { return 'unknown' }
    $latest = $null
    $label = ''
    foreach ($entry in $refs) {
        if ($entry.ref -cnotlike 'refs/tags/*') { continue }
        $tag = $entry.ref.Substring(10)
        $key = Convert-StableVersion $tag
        if ($key -and (-not $latest -or $key -gt $latest)) {
            $latest = $key
            $label = $tag -replace '^[vV]', ''
        }
    }
    if (-not $latest) { return 'unknown' }
    if ($latest -gt $Installed) { return "new $label" }
    if ($latest -lt $Installed) { return "ahead $label" }
    'current'
}
$Installed = Convert-StableVersion $Current
if ($Compare) {
    Compare-Tags ([Console]::In.ReadToEnd())
    exit
}
if (-not $Installed -or -not $Cache) { exit 2 }
if ([IO.File]::Exists($Cache)) {
    $raw = [IO.File]::ReadAllText($Cache)
    $old = $raw.Trim()
    if ($raw.EndsWith([Environment]::NewLine) -and
        $old -match '^([^ ]+) (current|unknown|(new|ahead) [0-9.]+)$' -and $Matches[1] -ceq $Current) {
        $age = [DateTime]::UtcNow - [IO.File]::GetLastWriteTimeUtc($Cache)
        $maxMinutes = if ($Matches[2] -eq 'unknown') { 5 } else { 60 }
        if ($age.TotalMinutes -ge 0 -and $age.TotalMinutes -lt $maxMinutes) { exit }
    }
}
$result = 'unknown'
try {
    $curl = Get-Command curl.exe -CommandType Application -ErrorAction Stop
    $payload = & $curl.Source -q --proto '=https' --connect-timeout 2 --max-time 4 `
        --max-filesize 1048576 --fail --silent `
        https://api.github.com/repos/iqubik/routerFW/git/matching-refs/tags/ 2>$null
    if ($LASTEXITCODE -eq 0) { $result = Compare-Tags ($payload -join "`n") }
} catch {
    # Ошибка сети или отсутствие curl не влияют на запуск билдера.
}
$Cache = [IO.Path]::GetFullPath($Cache)
$scratch = $Cache + '.' + [guid]::NewGuid().ToString('N')
try {
    # CMD findstr /x ожидает CRLF; файлы от первой версии перезаписываем.
    [IO.File]::WriteAllText($scratch, "$Current $result" + [Environment]::NewLine, [Text.Encoding]::ASCII)
    if ([IO.File]::Exists($Cache)) {
        [IO.File]::Replace($scratch, $Cache, [Management.Automation.Language.NullString]::Value)
    } else {
        [IO.File]::Move($scratch, $Cache)
    }
} finally {
    if ([IO.File]::Exists($scratch)) { [IO.File]::Delete($scratch) }
}
# checksum:MD5=aa4919393f3ef3ab69b974f868e1f282