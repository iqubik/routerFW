param(
    [Parameter(Mandatory = $true)][string]$SourceDir,
    [Parameter(Mandatory = $true)][string]$Temporary,
    [Parameter(Mandatory = $true)][string]$Fresh,
    [Parameter(Mandatory = $true)][string]$Latest
)

$ErrorActionPreference = 'Stop'
# Windows PowerShell может унаследовать PSModulePath от pwsh и не найти свой Get-FileHash.
function Get-ArchiveDigest([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    try {
        $hash = [Security.Cryptography.SHA256]::Create()
        try {
            return [BitConverter]::ToString($hash.ComputeHash($stream)).Replace('-', '')
        } finally { $hash.Dispose() }
    } finally { $stream.Dispose() }
}

$required = @('HEAD.txt', 'branch.txt', 'status.txt', 'untracked-paths.txt',
    'diff.patch', 'stat.txt', 'diff-check.txt', 'git-warnings.txt', 'README.txt', 'WORKTREE_TREE.md')
try {
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    # .NET открывает путь буквально. В ZIP идут только файлы из перечня, без самого архива.
    $builder = [IO.Compression.ZipFile]::Open($Temporary, [IO.Compression.ZipArchiveMode]::Create)
    try {
        foreach ($name in $required) {
            $source = [IO.Path]::Combine($SourceDir, $name)
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $builder, $source, $name, [IO.Compression.CompressionLevel]::Optimal)
        }
    } finally { $builder.Dispose() }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 3
}

try {
    $archive = [IO.Compression.ZipFile]::OpenRead($Temporary)
    try {
        foreach ($name in $required) {
            $entries = @($archive.Entries | Where-Object { $_.FullName -ceq $name })
            if ($entries.Count -ne 1 -or ($name -eq 'WORKTREE_TREE.md' -and $entries[0].Length -lt 64)) {
                throw [IO.InvalidDataException]::new($name)
            }
            $stream = $entries[0].Open()
            try { $stream.CopyTo([IO.Stream]::Null) } finally { $stream.Dispose() }
        }
    } finally { $archive.Dispose() }
    [IO.File]::Move($Temporary, $Fresh)
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 2
}

try {
    # Старый diff.zip остаётся на месте до сверки копии; архив с меткой времени сохраняем при любой ошибке.
    $expected = Get-ArchiveDigest $Fresh
    [IO.File]::Copy($Fresh, $Temporary)
    if ($expected -cne (Get-ArchiveDigest $Temporary)) { throw [IO.InvalidDataException]::new('SHA256: diff.zip.staged') }
    if ([IO.File]::Exists($Latest)) {
        [IO.File]::Replace($Temporary, $Latest, [NullString]::Value)
    } else {
        [IO.File]::Move($Temporary, $Latest)
    }
    $actual = Get-ArchiveDigest $Latest
    if ($expected -cne $actual) { throw [IO.InvalidDataException]::new('SHA256: diff.zip') }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    Remove-Item -LiteralPath $Temporary -Force -ErrorAction SilentlyContinue
}
exit 0
