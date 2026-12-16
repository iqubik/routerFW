# RouterFW: обновление более ранней отдельной установки Windows.
# План и журнал имеют узкую область: только служебные файлы из манифеста BAT.
# 0 — готово, 3 — отказ без активации, 4 — нужно восстановление,
# 5 — обновление не удалось, откат выполнен, 10 — восстанавливать нечего.
param(
    [Parameter(Mandatory=$true)]
    [ValidateSet('plan','apply','recover')][string]$Mode,
    [Parameter(Mandatory=$true)][string]$Target
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version 2
$Utf8 = New-Object Text.UTF8Encoding($false,$true)
$VersionPath = 'system/version.env'
$BaselinePath = 'system/update_baseline.bat.tsv'
$ManagedPath = 'system/update_managed.bat.txt'
$Cmp = [StringComparison]::OrdinalIgnoreCase
$HashPattern = '^[0-9a-f]{64}$'

# Win32 нужен для проверки псевдонимов и ссылок и для переименования
# с записью на диск. Файлы транзакции находятся на том же томе, что цель.
Add-Type -TypeDefinition @'
using System;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using Microsoft.Win32.SafeHandles;

public static class RouterFWUpdateIO {
    [StructLayout(LayoutKind.Sequential)]
    private struct FileInformation {
        public uint Attributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime, LastAccessTime, LastWriteTime;
        public uint VolumeSerialNumber, FileSizeHigh, FileSizeLow, NumberOfLinks, FileIndexHigh, FileIndexLow;
    }
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern uint GetFileAttributes(string path);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern SafeFileHandle CreateFile(string path, uint access, uint sharing,
        IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern uint GetFinalPathNameByHandle(SafeFileHandle file, StringBuilder path, uint length, uint flags);
    [DllImport("kernel32.dll", SetLastError=true)]
    private static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInformation information);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern bool MoveFileEx(string source, string target, uint flags);
    private static Exception IoError(int code, string reason, string path) {
        return new Win32Exception(code, reason + ": " + path);
    }
    private static Exception BadProfile(string reason) {
        return new FormatException(reason);
    }

    public static int Attributes(string path) {
        uint value = GetFileAttributes(path);
        if (value != 0xffffffff) return (int)value;
        int error = Marshal.GetLastWin32Error();
        if (error == 2 || error == 3) return -1;
        throw IoError(error, "UPDATE_IO_INSPECT", path);
    }
    public static string DirectoryName(string source) {
        using (SafeFileHandle file = CreateFile(source, 0, 7, IntPtr.Zero, 3, 0x02000000, IntPtr.Zero)) {
            if (file.IsInvalid) throw IoError(Marshal.GetLastWin32Error(), "UPDATE_IO_OPEN", source);
            StringBuilder path = new StringBuilder(32768);
            uint length = GetFinalPathNameByHandle(file, path, (uint)path.Capacity, 0);
            if (length == 0 || length >= path.Capacity)
                throw IoError(Marshal.GetLastWin32Error(), "UPDATE_IO_RESOLVE", source);
            return path.ToString();
        }
    }
    public static void RequireOneLink(SafeFileHandle file, string path) {
        FileInformation information;
        if (!GetFileInformationByHandle(file, out information))
            throw IoError(Marshal.GetLastWin32Error(), "UPDATE_IO_OPENED_FILE", path);
        if (information.NumberOfLinks != 1)
            throw BadProfile("UPDATE_IO_HARDLINK: " + path);
    }
    public static void MoveDurably(string source, string target, bool replace) {
        if (!MoveFileEx(source, target, replace ? 9u : 8u))
            throw IoError(Marshal.GetLastWin32Error(), "UPDATE_IO_ACTIVATE", target);
    }
    public static string[] MissingProfileSettings(string text) {
        var found = new HashSet<string>(StringComparer.Ordinal);
        var matcher = new Regex(@"^[ \t]*(?:export[ \t]+)?([A-Za-z_][A-Za-z0-9_]*)\+?=");
        char quote = '\0';
        bool continued = false;
        string[] lines = text.Split('\n');
        for (int lineNumber = 0; lineNumber < lines.Length; lineNumber++) {
            // The empty item after final LF is not a continuation line.
            string raw = lines[lineNumber];
            if (lineNumber == lines.Length - 1 && raw.Length == 0) break;
            string line = raw.EndsWith("\r") ? raw.Substring(0, raw.Length - 1) : raw;
            int start = 0;
            if (quote == '\0' && !continued) {
                string trim = line.TrimStart(' ', '\t');
                if (trim.Length == 0 || trim[0] == '#') continue;
                Match assignment = matcher.Match(line);
                if (!assignment.Success) throw BadProfile("UPDATE_PROFILE_NON_ASSIGNMENT");
                found.Add(assignment.Groups[1].Value);
                start = assignment.Length;
            }
            continued = false;
            bool endOfValue = false;
            for (int i = start; i < line.Length; i++) {
                char c = line[i];
                if (quote != '\'' && c == '\\') {
                    if (endOfValue) throw BadProfile("UPDATE_PROFILE_COMMAND");
                    if (i + 1 == line.Length) continued = true;
                    else i++;
                    continue;
                }
                if (quote != '\'' && (c == '\u0060' || (c == '$' && i + 1 < line.Length && line[i+1] == '(')))
                    throw BadProfile("UPDATE_PROFILE_DYNAMIC");
                if (quote != '\0') {
                    if (c == quote) quote = '\0';
                    continue;
                }
                if (c == ' ' || c == '\t') { endOfValue = true; continue; }
                if (endOfValue) {
                    if (c == '#') break;
                    throw BadProfile("UPDATE_PROFILE_COMMAND");
                }
                if (c == '\'' || c == '"') quote = c;
                else if ("();|&<>".IndexOf(c) >= 0) throw BadProfile("UPDATE_PROFILE_OPERATOR");
            }
        }
        if (quote != '\0' || continued) throw BadProfile("UPDATE_PROFILE_UNFINISHED");
        if (!found.Contains("PROFILE_NAME") && !found.Contains("TARGET_PROFILE"))
            throw BadProfile("UPDATE_PROFILE_NO_ID");
        var missing = new List<string>();
        foreach (string key in new[] { "SRC_PREBUILT", "SRC_PREBUILT_HOST_TOOLS",
                    "SRC_PREBUILT_TOOLCHAIN", "SRC_PREBUILT_LLVM" }) {
            if (!found.Contains(key)) missing.Add(key);
        }
        // Old pinned profiles inferred component off from absent individual pins.
        if (missing.Count != 0 && found.Contains("SRC_PREBUILT_SOURCE_COMMIT"))
            throw BadProfile("UPDATE_PROFILE_LEGACY_PIN");
        return missing.ToArray();
    }
}
'@

function Assert-Directory([string]$Path) {
    $cursor = $Path
    while ($cursor) {
        $attrs = [RouterFWUpdateIO]::Attributes($cursor)
        if ($attrs -lt 0 -or !($attrs -band 16) -or ($attrs -band 1024)) {
            throw "UPDATE_PARENT_INVALID: $cursor"
        }
        $cursor = [IO.Path]::GetDirectoryName($cursor)
    }
}
function Resolve-Install([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path).TrimEnd('\')
    if ($full -notmatch '^[A-Za-z]:\\[^\\]' -or $full.IndexOf(':',2) -ge 0) { throw "UPDATE_LOCAL_TARGET_REQUIRED: $Path" }
    Assert-Directory $full
    $canonical = [RouterFWUpdateIO]::DirectoryName($full)
    if (![string]::Equals($canonical, '\\?\' + $full, $Cmp)) { throw "UPDATE_TARGET_ALIAS: $Path" }
    $full
}
function Assert-PlainFile([string]$Path, [bool]$AllowMissing=$false) {
    Assert-Directory ([IO.Path]::GetDirectoryName($Path))
    $attrs = [RouterFWUpdateIO]::Attributes($Path)
    if ($AllowMissing -and $attrs -lt 0) { return $false }
    if ($attrs -lt 0 -or ($attrs -band 1040)) { throw "UPDATE_FILE_INVALID: $Path" }
    $true
}
function Open-Read([string]$Path) {
    [void](Assert-PlainFile $Path)
    $stream = [IO.File]::Open($Path,'Open','Read','Read')
    try { [RouterFWUpdateIO]::RequireOneLink($stream.SafeFileHandle,$Path) }
    catch { $stream.Dispose(); throw }
    $stream
}
function Read-Text([string]$Path, [int]$Limit=1048576) {
    $stream = Open-Read $Path
    try {
        if ($stream.Length -gt $Limit) { throw "UPDATE_METADATA_TOO_LARGE: $Path" }
        $reader = New-Object IO.StreamReader($stream,$Utf8,$false)
        try { $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $stream.Dispose() }
}
function Digest([string]$Path) {
    if (!(Assert-PlainFile $Path $true)) { return '-' }
    $stream = Open-Read $Path
    $sha = [Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose(); $stream.Dispose() }
}
function Copy-Durable([string]$Source, [string]$Destination) {
    $inputFile = Open-Read $Source
    try {
        $output = [IO.File]::Open($Destination,'CreateNew','Write','None')
        try { $inputFile.CopyTo($output); $output.Flush($true) } finally { $output.Dispose() }
    } finally { $inputFile.Dispose() }
}
function Byte-Digest([byte[]]$Bytes) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function Checked-Profile([string]$Path) {
    if ($Path -cnotmatch '^profiles/[A-Za-z0-9_][A-Za-z0-9_.-]*\.conf$' -or
        $Path -match '/(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)') { throw "UPDATE_PROFILE_PATH_INVALID: $Path" }
    $Path
}
function Profile-Append([string]$File) {
    $stream = Open-Read $File
    $bytes = New-Object IO.MemoryStream
    try {
        if ($stream.Length -gt 1048576) { throw 'UPDATE_PROFILE_TOO_LARGE' }
        $stream.CopyTo($bytes)
        $before = $bytes.ToArray()
        $rawText = $Utf8.GetString($before)
        $content = $rawText.TrimStart([char]0xfeff)
        if ($content -match '[\x00-\x08\x0b\x0c\x0e-\x1f]|\r(?!\n)') { throw 'UPDATE_PROFILE_ENCODING' }
        $missing = @([RouterFWUpdateIO]::MissingProfileSettings($content))
        if (!$missing.Count) { return $null }
        # Только валидный финальный футер F заменяем новым, остальное остаётся побайтно.
        $footer = [regex]::Match($rawText,'(?m)^# checksum:MD5=([0-9a-fA-F]{32})\r?\n?\z')
        $md5 = $null
        if ($footer.Success) {
            $offset = $Utf8.GetByteCount($rawText.Substring(0,$footer.Index))
            $candidate = [Security.Cryptography.MD5]::Create()
            $oldHash = [BitConverter]::ToString($candidate.ComputeHash($before,0,$offset)).Replace('-','').ToLowerInvariant()
            if ($oldHash -ceq $footer.Groups[1].Value.ToLowerInvariant()) {
                $bytes.SetLength($offset)
                $bytes.Position = $offset
                $md5 = $candidate
            } else { $candidate.Dispose() }
        }
        $newline = [regex]::Match($content,'\r?\n').Value
        if (!$newline) { $newline = [Environment]::NewLine }
        $suffix = ''
        if (!$md5 -and !$content.EndsWith([char]10)) { $suffix = $newline }
        foreach ($key in $missing) {
            $value = 'auto'
            if ($key -ceq 'SRC_PREBUILT') { $value = 'off' }
            $suffix += '{0}="{1}"{2}' -f $key,$value,$newline
        }
        $suffixBytes = $Utf8.GetBytes($suffix)
        $bytes.Write($suffixBytes,0,$suffixBytes.Length)
        if ($md5) {
            try {
                $hash = [BitConverter]::ToString($md5.ComputeHash($bytes.ToArray())).Replace('-','').ToLowerInvariant()
                $trailer = $Utf8.GetBytes('# checksum:MD5=' + $hash)
                $bytes.Write($trailer,0,$trailer.Length)
            } finally { $md5.Dispose() }
        }
        $after = $bytes.ToArray()
        [pscustomobject]@{ Before=(Byte-Digest $before); After=(Byte-Digest $after); Bytes=$after; Flags=($missing -join ',') }
    } finally { $bytes.Dispose(); $stream.Dispose() }
}
function Write-ProfileStage([string]$Destination,$Profile,$Row) {
    if (!$Profile -or $Profile.Before -cne $Row.Before -or $Profile.After -cne $Row.After -or $Profile.Flags -cne $Row.Flags) {
        throw "UPDATE_PROFILE_CHANGED: $($Row.Path)"
    }
    $output = [IO.File]::Open($Destination,'CreateNew','Write','None')
    try { $output.Write($Profile.Bytes,0,$Profile.Bytes.Length); $output.Flush($true) } finally { $output.Dispose() }
    [IO.File]::SetAttributes($Destination,[IO.FileAttributes]$Row.Attributes)
}
function Replace-Profile([string]$Stage,[string]$Destination,$Row) {
    if ([RouterFWUpdateIO]::Attributes($Destination) -ne $Row.Attributes -or
        [RouterFWUpdateIO]::Attributes($Stage) -ne $Row.Attributes) { throw "UPDATE_PROFILE_ATTRIBUTES: $($Row.Path)" }
    # ReplaceFile сохраняет существующие разрешения назначения Windows.
    [IO.File]::Replace($Stage,$Destination,[NullString]::Value)
    $output = [IO.File]::Open($Destination,'Open','ReadWrite','Read')
    try { $output.Flush($true) } finally { $output.Dispose() }
}
function Write-Receipt([string]$Path, $Value) {
    Assert-Directory ([IO.Path]::GetDirectoryName($Path))
    $temporary = Join-Path ([IO.Path]::GetDirectoryName($Path)) ('.write-' + [Guid]::NewGuid().ToString('N'))
    $data = $Utf8.GetBytes(($Value | ConvertTo-Json -Depth 8 -Compress) + [Environment]::NewLine)
    $output = [IO.File]::Open($temporary,'CreateNew','Write','None')
    try { $output.Write($data,0,$data.Length); $output.Flush($true) } finally { $output.Dispose() }
    [RouterFWUpdateIO]::MoveDurably($temporary,$Path,$false)
}
function Read-Receipt([string]$Path) { Read-Text $Path | ConvertFrom-Json }
function Checked-Relative([string]$Path) {
    if ($Path -cnotin @('_Builder.bat','.dockerignore') -and $Path -cnotmatch '^system/(?:[a-zA-Z0-9_.-]+/)*[a-zA-Z0-9_.-]+$') {
        throw "UPDATE_UNMANAGED_PATH: $Path"
    }
    foreach ($part in $Path.Split('/')) {
        if ($part.EndsWith('.') -or $part -match '^(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)') { throw "UPDATE_SERVICE_PATH_INVALID: $Path" }
    }
    $Path
}
function Numeric-Version([string]$Value) {
    $m = [regex]::Match($Value,'^[vV]?([0-9]{1,6})\.([0-9]{1,6})(?:\.([0-9]{1,6}))?$')
    if (!$m.Success) { throw "UPDATE_INVALID_VERSION: $Value" }
    [version]::new([int]$m.Groups[1].Value,[int]$m.Groups[2].Value,[int]$m.Groups[3].Value)
}
function Read-Version([string]$Path) {
    $matches = [regex]::Matches((Read-Text $Path 4096),'(?m)^ROUTERFW_VERSION=([^\r\n]*)\r?$')
    if ($matches.Count -ne 1) { throw "UPDATE_VERSION_AMBIGUOUS: $Path" }
    $value = $matches[0].Groups[1].Value
    [void](Numeric-Version $value)
    $value
}
# F и пакер подписывают ASCII-метаданные; футер не является строкой списка.
function Read-UpdateMetadata([string]$Path) {
    $text = Read-Text $Path
    $footer = [regex]::Match($text,'(?m)^# checksum:MD5=([0-9a-fA-F]{32})\r?\n?\z')
    if (!$footer.Success) { return $text }
    $body = $text.Substring(0,$footer.Index)
    $md5 = [Security.Cryptography.MD5]::Create()
    try { $actual = [BitConverter]::ToString($md5.ComputeHash($Utf8.GetBytes($body))).Replace('-','').ToLowerInvariant() }
    finally { $md5.Dispose() }
    if ($actual -cne $footer.Groups[1].Value.ToLowerInvariant()) { throw "UPDATE_METADATA_CHECKSUM_MISMATCH: $Path" }
    return $body
}
function Read-Catalog([string]$SourceRoot) {
    $paths = @{}
    foreach ($line in (Read-UpdateMetadata (Join-Path $SourceRoot $ManagedPath)) -split '\r?\n') {
        if ($line -ceq '') { continue }
        $path = Checked-Relative $line
        if ($paths.ContainsKey($path)) { throw "UPDATE_DUPLICATE_MANAGED: $path" }
        $paths[$path] = $path
    }
    foreach ($required in @('_Builder.bat','.dockerignore',$VersionPath,'system/update_install.ps1',$ManagedPath,$BaselinePath)) {
        if (!$paths.ContainsKey($required) -or $paths[$required] -cne $required) { throw "UPDATE_MANIFEST_INCOMPLETE: $required" }
    }
    $baselines = @{}
    foreach ($line in (Read-UpdateMetadata (Join-Path $SourceRoot $BaselinePath)) -split '\r?\n') {
        if ($line -ceq '') { continue }
        $parts = $line.Split([char]9)
        if ($parts.Count -ne 3 -or $parts[2] -cnotmatch $HashPattern) { throw 'UPDATE_BASELINE_INVALID' }
        $version = (Numeric-Version $parts[0]).ToString()
        $path = Checked-Relative $parts[1]
        if (!$paths.ContainsKey($path) -or $paths[$path] -cne $path) { throw "UPDATE_BASELINE_UNMANAGED: $path" }
        if (!$baselines.ContainsKey($version)) {
            $baselines[$version] = @{ Label = $parts[0]; Hashes = @{} }
        }
        $old = $baselines[$version].Hashes
        if ($old.ContainsKey($path)) { throw "UPDATE_BASELINE_DUPLICATE: $($parts[0]): $path" }
        $old[$path] = $parts[2]
    }
    # Сначала ставим лаунчер, который распознаёт pending, а файл версии — в самом конце.
    [string[]]$ordered = @($paths.Values | Where-Object { $_ -cne $VersionPath -and $_ -cne '_Builder.bat' })
    [array]::Sort($ordered,[StringComparer]::Ordinal)
    @{ Paths = @('_Builder.bat') + @($ordered) + @($VersionPath); Baselines = $baselines }
}
function Assert-WindowsOnly([string]$Root) {
    if ([RouterFWUpdateIO]::Attributes((Join-Path $Root '_Builder.sh')) -ge 0) {
        throw "UPDATE_MIXED_INSTALL: $Root"
    }
}
function Installed-Version([hashtable]$Catalog,[string]$Root) {
    $launcher = Join-Path $Root '_Builder.bat'
    if (!(Assert-PlainFile $launcher $true)) { throw 'UPDATE_LAUNCHER_MISSING' }
    $marker = Join-Path $Root $VersionPath
    if (Assert-PlainFile $marker $true) { return (Read-Version $marker) }
    $launchDigest = Digest $launcher
    $matches = @($Catalog.Baselines.Values | Where-Object { $_.Hashes['_Builder.bat'] -ceq $launchDigest })
    if ($matches.Count -ne 1) {
        throw 'UPDATE_UNKNOWN_LEGACY_VERSION'
    }
    $matches[0].Label
}
function Known-Hashes([hashtable]$Catalog,[string]$Version) {
    $baseline = $Catalog.Baselines[(Numeric-Version $Version).ToString()]
    if (!$baseline) { return @{} }
    $baseline.Hashes
}
function Make-Plan([hashtable]$Catalog, [string]$SourceRoot, [string]$Root,[string]$InstalledVersion) {
    $old = Known-Hashes $Catalog $InstalledVersion
    $profiles = Join-Path $Root 'profiles'
    foreach ($path in $Catalog.Paths) {
        if ($path -ceq $VersionPath -and [RouterFWUpdateIO]::Attributes($profiles) -ge 0) {
            # Даже перечислять профили сквозь junction не нужно.
            Assert-Directory $profiles
            foreach ($file in Get-ChildItem -LiteralPath $profiles -Filter '*.conf' -File -Force | Sort-Object Name) {
                try {
                    $relative = Checked-Profile ('profiles/' + $file.Name)
                    $attrs = [RouterFWUpdateIO]::Attributes($file.FullName)
                    if ($attrs -lt 0 -or ($attrs -band 1041)) { throw 'UPDATE_PROFILE_LINK_OR_READONLY' }
                    $profile = Profile-Append $file.FullName
                    if ($profile) {
                        [pscustomobject]@{ Path=$relative; Before=$profile.Before; After=$profile.After; Action='profile-migrate'
                            Number=0; Attributes=$attrs; Flags=$profile.Flags }
                    }
                } catch { Write-Host ("PROFILE_SKIPPED {0}: {1}" -f $file.Name,$_.Exception.Message) }
            }
        }
        $candidate = Digest (Join-Path $SourceRoot $path)
        if ($candidate -ceq '-') { throw "UPDATE_PAYLOAD_MISSING: $path" }
        $before = Digest (Join-Path $Root $path)
        $knownOld = $old[$path]
        if (!$knownOld) { $knownOld = '-' }
        if ($before -ceq $candidate) { $action = 'keep' }
        elseif ($before -ceq '-') { $action = 'add' }
        elseif ($before -ceq $knownOld) { $action = 'replace' }
        else { $action = 'conflict' }
        [pscustomobject]@{ Path=$path; Before=$before; After=$candidate; Action=$action; Number=0; Attributes=0; Flags='' }
    }
}
function Get-HelperText([string]$SourceRoot,[string]$Key,[string]$Fallback) {
    $fromLauncher = [Environment]::GetEnvironmentVariable($Key)
    if ($fromLauncher) { return $fromLauncher }
    $lang = $env:SYS_LANG
    if (!$lang) { $lang = $env:ROUTERFW_LANG }
    if ($lang -match '^(ru|en|fa|zh)(?:[-_].*)?$') { $lang = $Matches[1].ToLowerInvariant() } else { $lang = 'en' }
    $table = Join-Path $SourceRoot "system/lang/release.$lang.env"
    try {
        if (Assert-PlainFile $table $true) {
            foreach ($line in (Read-Text $table) -split '\r?\n') {
                if ($line.StartsWith($Key+'=',[StringComparison]::Ordinal)) {
                    return $line.Substring($Key.Length+1)
                }
            }
        }
    } catch { } # Сообщение о результате не должно менять состояние транзакции.
    $Fallback
}
function Approve-Plan($Rows,[string]$Operation,[string]$SourceRoot) {
    foreach ($row in $Rows) {
        if ($row.Action -ceq 'profile-migrate') { Write-Host ("PROFILE_ADD_MISSING {0}: {1}" -f $row.Path,$row.Flags) }
        else { Write-Host ('{0,-8} {1}' -f $row.Action.ToUpperInvariant(),$row.Path) }
    }
    $migrations = @($Rows | Where-Object { $_.Action -ceq 'profile-migrate' })
    Write-Host ((Get-HelperText $SourceRoot "Unpack_UpdateProfileCount" "Profiles adding missing settings: @1@. Other profile data and caches stay intact.").Replace("@1@",[string]$migrations.Count))
    $conflicts = @($Rows | Where-Object { $_.Action -ceq 'conflict' })
    if (!$conflicts.Count) { return $true }
    Write-Host ((Get-HelperText $SourceRoot "Unpack_UpdateConflictPaths" "Unrecognized or modified service files:") + " " + ($conflicts.Path -join ", "))
    if ($Operation -ieq 'apply' -and ![Console]::IsInputRedirected -and ![Console]::IsOutputRedirected) {
        $prompt = Get-HelperText $SourceRoot 'Unpack_UpdateConflictChoice' '[B] Back up and replace; [Enter/0] cancel'
        return ((Read-Host $prompt) -ieq 'B')
    }
    $false
}
function Seal-Plan($Confirmed,$Rows) {
    if ($Confirmed.Count -ne $Rows.Count) { throw 'UPDATE_PATHS_CHANGED' }
    $n = 0
    for ($i=0;$i -lt $Rows.Count;$i++) {
        $row = $Rows[$i]
        $accepted = $Confirmed[$i]
        foreach ($key in @('Path','Before','After','Action','Attributes','Flags')) {
            if ($row.$key -cne $accepted.$key) { throw "UPDATE_PLAN_CHANGED: $($row.Path)" }
        }
        if ($row.Action -ceq 'conflict') { $row.Action = 'replace-backed-up' }
        if ($row.Action -cne 'keep') { $n++ }
        $row.Number = $n
    }
}
function Has-Pending([string]$State) {
    if ([RouterFWUpdateIO]::Attributes($State) -lt 0) { return $false }
    Assert-Directory $State
    Assert-PlainFile (Join-Path $State 'pending.json') $true
}
function Open-UpdateLock([string]$State) {
    Assert-Directory $State
    $path = Join-Path $State 'lock'
    [void](Assert-PlainFile $path $true)
    $file = [IO.File]::Open($path,'OpenOrCreate','ReadWrite','None')
    try { [RouterFWUpdateIO]::RequireOneLink($file.SafeFileHandle,$path) }
    catch { $file.Dispose(); throw }
    $file
}
function Receipt-Path([string]$Transaction, [int]$Number, [string]$Phase) {
    Join-Path $Transaction ('receipts/{0:D4}.{1}.json' -f $Number,$Phase)
}
function Step-Receipt($Row,[string]$Phase) {
    @{ Path=$Row.Path; Before=$Row.Before; After=$Row.After; Action=$Row.Action; Number=$Row.Number
       Attributes=$Row.Attributes; Flags=$Row.Flags; Phase=$Phase }
}
function Check-Step($Receipt,$Row,[string]$Phase) {
    foreach ($key in @('Path','Before','After','Action','Number','Attributes','Flags')) {
        if ($Receipt.$key -cne $Row.$key) { throw "UPDATE_STEP_MISMATCH: $Phase $($Row.Path)" }
    }
    if ($Receipt.Phase -cne $Phase) { throw "UPDATE_STEP_PHASE_INVALID: $($Row.Path)" }
}
function Finish-Transaction([string]$State,[string]$Transaction) {
    $active = Join-Path $State 'pending.json'
    [void](Assert-PlainFile $active)
    [RouterFWUpdateIO]::MoveDurably($active,(Join-Path $Transaction 'finished-pending.json'),$false)
}

function Recover-Update([string]$Root,[string]$State,[hashtable]$Catalog,[string]$SourceVersion) {
    $pending = Read-Receipt (Join-Path $State 'pending.json')
    if ($pending.Schema -cne 1 -or $pending.Transaction -cnotmatch '^txn-[0-9a-f]{32}$' -or
        $pending.PlanSha256 -cnotmatch $HashPattern) { throw 'UPDATE_PENDING_INVALID' }
    $transaction = Join-Path $State $pending.Transaction
    Assert-Directory $transaction
    $planPath = Join-Path $transaction 'plan.json'
    if ((Digest $planPath) -cne $pending.PlanSha256) { throw 'UPDATE_PLAN_DIGEST' }
    $plan = Read-Receipt $planPath
    if ($plan.Schema -cne 1 -or $plan.Platform -cne 'bat' -or
        (Numeric-Version $plan.From) -ge (Numeric-Version $plan.To) -or
        (Numeric-Version $plan.To) -ne (Numeric-Version $SourceVersion) -or
        ![string]::Equals($plan.Target,$Root,$Cmp)) { throw 'UPDATE_PLAN_IDENTITY' }
    $old = Known-Hashes $Catalog $plan.From
    $rows = @($plan.Rows)
    if ($rows.Count -lt $Catalog.Paths.Count -or $rows[-1].Path -cne $VersionPath) { throw 'UPDATE_PLAN_PATHS' }
    $commit = Join-Path $transaction 'committed.json'
    $rollback = Join-Path $transaction 'rolled-back.json'
    $committed = Assert-PlainFile $commit $true
    $rolledBack = Assert-PlainFile $rollback $true
    if ($committed -and $rolledBack) { throw 'UPDATE_CLOSURES_CONFLICT' }
    foreach ($closure in @($commit,$rollback)) {
        if ((Assert-PlainFile $closure $true) -and (Read-Receipt $closure).PlanSha256 -cne $pending.PlanSha256) {
            throw 'UPDATE_CLOSURE_INVALID'
        }
    }
    Assert-Directory (Join-Path $transaction 'receipts')
    $entered = @()
    $n = 0
    $serviceIndex = 0
    $profilePaths = @{}
    $incomplete = $false
    for ($i=0; $i -lt $rows.Count; $i++) {
        $row = $rows[$i]
        if ($row.Action -ceq 'profile-migrate') {
            $path = Checked-Profile $row.Path
            if ($serviceIndex -ne ($Catalog.Paths.Count - 1) -or $profilePaths.ContainsKey($path) -or
                $row.Attributes -lt 0 -or ($row.Attributes -band 1041)) { throw "UPDATE_PENDING_PROFILE_PATH: $path" }
            $profilePaths[$path] = $true
        } else {
            $path = Checked-Relative $row.Path
            if ($serviceIndex -ge $Catalog.Paths.Count -or $path -cne $Catalog.Paths[$serviceIndex] -or
                $row.Attributes -ne 0 -or $row.Flags -cne '') { throw "UPDATE_PENDING_SERVICE_PATH: $path" }
            $serviceIndex++
        }
        if ($row.After -cnotmatch $HashPattern) { throw "UPDATE_PENDING_MANAGED_DIGEST: $path" }
        $before = $row.Before
        $presentPath = Join-Path $Root $path
        $current = Digest $presentPath
        if ($row.Action -ceq 'profile-migrate' -and [RouterFWUpdateIO]::Attributes($presentPath) -ne $row.Attributes) {
            throw "UPDATE_RECOVERY_PROFILE_ATTRIBUTES: $path"
        }
        if ($row.Action -ceq 'keep') {
            if ($path -ceq $VersionPath -or $before -cne $row.After -or $current -cne $before -or $row.Number -cne $n) { throw "UPDATE_RECOVERY_CONFLICT: $path" }
            continue
        }
        $n++
        if ($row.Number -cne $n -or $before -ceq $row.After) { throw "UPDATE_STEP_INVALID: $path" }
        switch -CaseSensitive ($row.Action) {
            'add' { if ($before -cne '-') { throw "UPDATE_STEP_ADD_INVALID: $path" } }
            'replace' { if ($before -cnotmatch $HashPattern -or $before -cne $old[$path]) { throw "UPDATE_PREIMAGE_INVALID: $path" } }
            'replace-backed-up' { if ($before -cnotmatch $HashPattern -or $before -ceq $old[$path]) { throw "UPDATE_APPROVED_PREIMAGE_INVALID: $path" } }
            'profile-migrate' {
                $addition = Profile-Append (Join-Path $transaction ('backup/' + $path))
                if (!$addition -or $addition.Before -cne $before -or $addition.After -cne $row.After -or $addition.Flags -cne $row.Flags) {
                    throw "UPDATE_PROFILE_PREIMAGE_INVALID: $path"
                }
            }
            default { throw "UPDATE_ACTION_INVALID: $path" }
        }
        $intent = Receipt-Path $transaction $n 'intent'
        $done = Receipt-Path $transaction $n 'done'
        $hasIntent = Assert-PlainFile $intent $true
        $hasDone = Assert-PlainFile $done $true
        if ($hasDone -and !$hasIntent) { throw "UPDATE_INTENT_MISSING: $path" }
        if ($hasIntent -and $incomplete) { throw "UPDATE_INTENT_ORDER: $path" }
        if (!$hasDone) { $incomplete = $true }
        if ($hasIntent) { Check-Step (Read-Receipt $intent) $row 'intent' }
        if ($hasDone) { Check-Step (Read-Receipt $done) $row 'done' }
        if ($committed) {
            if (!$hasDone -or $current -cne $row.After) { throw "UPDATE_FINALIZATION_CONFLICT: $path" }
        } else {
            if ($current -cne $before -and (!$hasIntent -or $rolledBack -or $current -cne $row.After)) {
                throw "UPDATE_RECOVERY_CONFLICT: $path"
            }
            if ($hasIntent -and !$rolledBack) {
                if ($row.Action -cne 'add' -and (Digest (Join-Path $transaction ('backup/' + $path))) -cne $before) {
                    throw "UPDATE_BACKUP_DIGEST: $path"
                }
                $entered += $row
            }
        }
    }
    if ($serviceIndex -ne $Catalog.Paths.Count) { throw 'UPDATE_MANAGED_PATHS_MISSING' }
    # Все файлы проверены до любого изменения. При конфликте живая установка
    # и журнал остаются как есть; при повторном откате уже восстановленное пропускаем.
    if (!$committed -and !$rolledBack) {
        [array]::Reverse($entered)
        foreach ($row in $entered) {
            $file = Join-Path $Root $row.Path
            $current = Digest $file
            if ($current -ceq $row.Before) { continue }
            if ($current -cne $row.After) { throw "UPDATE_RECOVERY_FILE_CHANGED: $($row.Path)" }
            if ($row.Action -ceq 'add') {
                [RouterFWUpdateIO]::MoveDurably($file,(Join-Path $transaction ('discard-' + [Guid]::NewGuid().ToString('N'))),$false)
            } else {
                $restore = Join-Path $transaction ('restore-' + [Guid]::NewGuid().ToString('N'))
                Copy-Durable (Join-Path $transaction ('backup/' + $row.Path)) $restore
                if ((Digest $restore) -cne $row.Before) { throw "UPDATE_BACKUP_CHANGED: $($row.Path)" }
                if ($row.Action -ceq 'profile-migrate') {
                    [IO.File]::SetAttributes($restore,[IO.FileAttributes]$row.Attributes)
                    Replace-Profile $restore $file $row
                } else { [RouterFWUpdateIO]::MoveDurably($restore,$file,$true) }
            }
        }
        foreach ($row in $rows) {
            if ((Digest (Join-Path $Root $row.Path)) -cne $row.Before) { throw "UPDATE_RESTORE_INVALID: $($row.Path)" }
        }
        Write-Receipt $rollback @{ PlanSha256=$pending.PlanSha256 }
    }
    Finish-Transaction $State $transaction
    if ($committed) { Write-Host 'UPDATE_FINALIZED' } else { Write-Host 'UPDATE_ROLLED_BACK' }
}

$lock = $null
$ownedPending = $false
$sourceRoot = $null
try {
    $sourceRoot = Resolve-Install ([IO.Path]::GetDirectoryName($PSScriptRoot))
    $root = Resolve-Install $Target
    if ([string]::Equals($sourceRoot,$root,$Cmp) -or $sourceRoot.StartsWith($root+'\',$Cmp) -or $root.StartsWith($sourceRoot+'\',$Cmp)) {
        throw 'UPDATE_SOURCE_TARGET_OVERLAP'
    }
    Assert-WindowsOnly $sourceRoot
    Assert-WindowsOnly $root
    $sourceVersion = Read-Version (Join-Path $sourceRoot $VersionPath)
    $catalog = Read-Catalog $sourceRoot
    $state = Join-Path $root '.routerfw-update'
    $pendingFound = Has-Pending $state
    if ($Mode -ieq 'recover') {
        if (!$pendingFound) { Write-Host 'UPDATE_NO_WORK'; exit 10 }
        $lock = Open-UpdateLock $state
        if (!(Has-Pending $state)) { Write-Host 'UPDATE_NO_WORK'; exit 10 }
        Recover-Update $root $state $catalog $sourceVersion
        exit 0
    }
    if ($pendingFound) {
        [Console]::Error.WriteLine('UPDATE_RECOVERY_REQUIRED')
        [Console]::Error.WriteLine((Get-HelperText $sourceRoot 'Unpack_UpdatePending' 'An earlier update must be recovered before continuing.'))
        exit 4
    }
    # Без маркера точное совпадение текущего лаунчера означает ремонт, не legacy.
    if ($Mode -ieq 'apply' -and !(Assert-PlainFile (Join-Path $root $VersionPath) $true)) {
        $currentLauncher = Digest (Join-Path $root '_Builder.bat')
        if ($currentLauncher -cne '-' -and $currentLauncher -ceq (Digest (Join-Path $sourceRoot '_Builder.bat'))) {
            Write-Host 'UPDATE_REPAIR_CURRENT'
            exit 11
        }
    }
    # Первый проход даже не создаёт каталог журнала в старой установке.
    $fromVersion = Installed-Version $catalog $root
    if ((Numeric-Version $fromVersion) -ge (Numeric-Version $sourceVersion)) {
        throw "UPDATE_OLDER_VERSION_ONLY: $fromVersion -> $sourceVersion"
    }
    Write-Host "RouterFW $fromVersion -> $sourceVersion"
    $confirmed = @(Make-Plan $catalog $sourceRoot $root $fromVersion)
    if (!(Approve-Plan $confirmed $Mode $sourceRoot)) {
        $message = Get-HelperText $sourceRoot 'Unpack_UpdateCancelled' 'Update cancelled. No files were changed.'
        [Console]::Error.WriteLine('UPDATE_CONFLICT_OR_CANCELED: ' + $message)
        exit 3
    }
    if ($Mode -ieq 'plan') { Write-Host 'UPDATE_PLAN_OK'; exit 0 }
    Write-Host (Get-HelperText $sourceRoot 'Unpack_UpdateCloseBuilder' 'Close any older Builder window and finish its builds before updating.')
    if ([RouterFWUpdateIO]::Attributes($state) -lt 0) { [void][IO.Directory]::CreateDirectory($state) }
    $lock = Open-UpdateLock $state
    if (Has-Pending $state) { [Console]::Error.WriteLine('UPDATE_RECOVERY_REQUIRED'); exit 4 }
    if ((Installed-Version $catalog $root) -cne $fromVersion) { throw 'UPDATE_VERSION_CHANGED' }
    $rows = @(Make-Plan $catalog $sourceRoot $root $fromVersion)
    Seal-Plan $confirmed $rows
    $id = 'txn-' + [Guid]::NewGuid().ToString('N')
    $tx = Join-Path $state $id
    foreach ($sub in @('stage','backup','receipts')) { [void][IO.Directory]::CreateDirectory((Join-Path $tx $sub)) }
    foreach ($row in $rows) {
        if ($row.Action -ceq 'keep') { continue }
        $stage = Join-Path $tx ('stage/' + $row.Path)
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($stage))
        if ($row.Action -cne 'add') {
            $backup = Join-Path $tx ('backup/' + $row.Path)
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($backup))
            Copy-Durable (Join-Path $root $row.Path) $backup
            if ((Digest $backup) -cne $row.Before) { throw "UPDATE_INSTALLED_CHANGED: $($row.Path)" }
        }
        if ($row.Action -ceq 'profile-migrate') {
            Write-ProfileStage $stage (Profile-Append $backup) $row
        } else { Copy-Durable (Join-Path $sourceRoot $row.Path) $stage }
        if ((Digest $stage) -cne $row.After) { throw "UPDATE_PAYLOAD_CHANGED: $($row.Path)" }
    }
    $planPath = Join-Path $tx 'plan.json'
    Write-Receipt $planPath @{ Schema=1; Platform='bat'; From=$fromVersion; To=$sourceVersion; Target=$root; Rows=$rows }
    $planSha = Digest $planPath
    Write-Receipt (Join-Path $state 'pending.json') @{ Schema=1; Transaction=$id; PlanSha256=$planSha }
    $ownedPending = $true
    foreach ($row in $rows) {
        $destination = Join-Path $root $row.Path
        if ((Digest $destination) -cne $row.Before) { throw "UPDATE_INSTALLED_CHANGED: $($row.Path)" }
        if ($row.Action -ceq 'keep') { continue }
        Write-Receipt (Receipt-Path $tx $row.Number 'intent') (Step-Receipt $row 'intent')
        $staged = Join-Path $tx ('stage/' + $row.Path)
        if ($row.Action -ceq 'profile-migrate') { Replace-Profile $staged $destination $row }
        else { [RouterFWUpdateIO]::MoveDurably($staged,$destination,($row.Action -cne 'add')) }
        if ((Digest $destination) -cne $row.After) { throw "UPDATE_POSTIMAGE_DIGEST: $($row.Path)" }
        Write-Receipt (Receipt-Path $tx $row.Number 'done') (Step-Receipt $row 'done')
    }
    foreach ($row in $rows) {
        if ((Digest (Join-Path $root $row.Path)) -cne $row.After) { throw "UPDATE_INSTALLED_CHANGED_BEFORE_COMMIT: $($row.Path)" }
    }
    Write-Receipt (Join-Path $tx 'committed.json') @{ PlanSha256=$planSha }
    Finish-Transaction $state $tx
    $ownedPending = $false
    Write-Host 'UPDATE_APPLIED'
    $backupLabel = Get-HelperText $sourceRoot 'Unpack_UpdateBackup' 'Original service backups:'
    Write-Host ($backupLabel + ' ' + (Join-Path $tx 'backup'))
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    if ($ownedPending) {
        try { Recover-Update $root $state $catalog $sourceVersion; exit 5 }
        catch { [Console]::Error.WriteLine($_.Exception.Message) }
    }
    if ($ownedPending -or ($Mode -ieq 'recover')) {
        [Console]::Error.WriteLine('UPDATE_RECOVERY_REQUIRED')
        if ($sourceRoot) {
            [Console]::Error.WriteLine((Get-HelperText $sourceRoot 'Unpack_UpdateRecoverConflict' 'Keep your backup. If a file changed after interruption, save it elsewhere and restore its expected previous or new copy before recovering again.'))
        }
        exit 4
    }
    exit 3
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
}
# checksum:MD5=25f2296d15bdb93fa6e71a2a65c05321