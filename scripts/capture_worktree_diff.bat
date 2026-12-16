@echo off
rem file: capture_worktree_diff.bat
rem Создает diff.zip для независимого аудита изменений рабочей копии routerFW.
rem Включает tracked, staged, unstaged, untracked и бинарные изменения.
rem Запуск из любого каталога; путь к репозиторию определяется по расположению скрипта.
rem Требует Git for Windows и Windows PowerShell с .NET ZIP API.
rem Не меняет исходные файлы и реальный Git index; создает только служебные outputs.
rem Output: diff.zip и artifacts\worktree_diffs\<timestamp>\ (оба пути игнорируются Git).
rem WORKTREE_TREE.md lists workspace paths except root .git, including Git-ignored/generated paths.
rem Index-only: does not read contents, and never follows reparse-point directories.
setlocal EnableExtensions DisableDelayedExpansion
set "GIT_OPTIONAL_LOCKS=0"

chcp 65001 >nul
cd /d "%~dp0.." || (
    echo [i18n] %~dp0
    exit /b 1
)
set "PROJECT_ROOT=%CD%"
set "CAPTURE_LANG=%SYS_LANG%"
if not defined CAPTURE_LANG set "CAPTURE_LANG=%ROUTERFW_LANG%"
set "CAPTURE_CATALOG=system\lang\en.env"
for %%L in (ru fa zh) do if /i "%CAPTURE_LANG%"=="%%L" set "CAPTURE_CATALOG=system\lang\%%L.env"
if not exist "%CAPTURE_CATALOG%" (
    echo [i18n] %CAPTURE_CATALOG% 1>&2
    exit /b 1
)
rem Do not enable delayed expansion: an untracked filename may contain !.
for /f "tokens=1,* delims==" %%K in ('findstr /B /L /C:"L_CAPTURE_" "%CAPTURE_CATALOG%"') do set "%%K=%%L"
if not defined L_CAPTURE_OVERWRITE (
    echo [i18n] %CAPTURE_CATALOG% 1>&2
    exit /b 1
)

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] %L_CAPTURE_GIT%
    exit /b 1
)

git rev-parse --is-inside-work-tree >nul 2>nul
if errorlevel 1 (
    echo [ERROR] %L_CAPTURE_NOT_REPO% "%PROJECT_ROOT%"
    exit /b 1
)

set "GIT_PREFIX="
for /f "eol=| delims=" %%P in ('git rev-parse --show-prefix 2^>nul') do set "GIT_PREFIX=%%P"
if defined GIT_PREFIX (
    echo [ERROR] %L_CAPTURE_ROOT%
    exit /b 1
)

set "HEAD_COMMIT="
for /f "delims=" %%H in ('git rev-parse HEAD 2^>nul') do set "HEAD_COMMIT=%%H"
if not defined HEAD_COMMIT (
    echo [ERROR] %L_CAPTURE_HEAD%
    exit /b 1
)

set "STAMP="
for /f "usebackq delims=" %%T in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Date -Format 'yyyyMMdd-HHmmss-fff'"`) do set "STAMP=%%T"
if not defined STAMP (
    echo [ERROR] %L_CAPTURE_STAMP%
    exit /b 1
)

set "OUT_ROOT=%PROJECT_ROOT%\artifacts\worktree_diffs"
set "OUT_DIR=%OUT_ROOT%\%STAMP%"
set "LATEST_ARCHIVE=%PROJECT_ROOT%\diff.zip"
set "TEMP_ARCHIVE=%OUT_DIR%\diff.new.zip"
set "FRESH_ARCHIVE=%OUT_DIR%\diff-%STAMP%.zip"
set "GIT_WARNINGS=%OUT_DIR%\git-warnings.txt"
set "UNTRACKED_PATHS=%OUT_DIR%\untracked-paths.txt"
set "TREE_INDEX=%OUT_DIR%\WORKTREE_TREE.md"

mkdir "%OUT_DIR%" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] %L_CAPTURE_CREATE_DIR% "%OUT_DIR%"
    exit /b 1
)

>"%OUT_DIR%\HEAD.txt" echo %HEAD_COMMIT%
git branch --show-current >"%OUT_DIR%\branch.txt" 2>>"%GIT_WARNINGS%"
git status --short --untracked-files=all >"%OUT_DIR%\status.txt" 2>>"%GIT_WARNINGS%"
if errorlevel 1 goto git_fail

git -c diff.autoRefreshIndex=false -c core.quotepath=false ls-files --others --exclude-standard >"%UNTRACKED_PATHS%" 2>>"%GIT_WARNINGS%"
if errorlevel 1 goto git_fail

set "WORKTREE_FILES=0"
for /f %%C in ('type "%OUT_DIR%\status.txt" ^| find /c /v ""') do set "WORKTREE_FILES=%%C"
set "UNTRACKED_FILES=0"
for /f %%C in ('type "%UNTRACKED_PATHS%" ^| find /c /v ""') do set "UNTRACKED_FILES=%%C"

if "%WORKTREE_FILES%"=="0" (
    echo [INFO] %L_CAPTURE_CLEAN%
    echo [INFO] %L_CAPTURE_PREVIOUS%
    echo [INFO] %L_CAPTURE_NO_FRESH%
    rd /s /q "%OUT_DIR%" >nul 2>&1
    exit /b 0
)

if exist "%LATEST_ARCHIVE%" (
    echo.
    echo [WARN] %L_CAPTURE_EXISTS% "%LATEST_ARCHIVE%"
    call :confirm_overwrite
    if errorlevel 1 (
        echo [INFO] %L_CAPTURE_CANCELLED%
        echo [INFO] %L_CAPTURE_NO_FRESH%
        rd /s /q "%OUT_DIR%" >nul 2>&1
        exit /b 0
    )
)

git -c diff.autoRefreshIndex=false -c core.quotepath=false diff --binary --full-index --find-renames --no-ext-diff HEAD -- . >"%OUT_DIR%\diff.patch" 2>>"%GIT_WARNINGS%"
if errorlevel 1 goto git_fail

git -c diff.autoRefreshIndex=false -c core.quotepath=false diff --stat HEAD -- . >"%OUT_DIR%\stat.txt" 2>>"%GIT_WARNINGS%"
if errorlevel 1 goto git_fail

rem Append untracked files as full binary patches. NUL is the Windows null device.
rem Delayed expansion is intentionally disabled so filenames containing ! remain intact.
for /f "usebackq eol=| delims=" %%F in ("%UNTRACKED_PATHS%") do (
    rem Код 1 означает как различия, так и пропавший файл. Даже пустой новый файл даёт заголовок diff.
    git -c diff.autoRefreshIndex=false -c core.quotepath=false diff --binary --full-index --no-ext-diff --no-index -- NUL "%%F" >"%OUT_DIR%\untracked-item.patch" 2>>"%GIT_WARNINGS%"
    if errorlevel 2 goto git_fail
    if not exist "%OUT_DIR%\untracked-item.patch" goto git_fail
    for %%Z in ("%OUT_DIR%\untracked-item.patch") do if %%~zZ EQU 0 goto git_fail
    type "%OUT_DIR%\untracked-item.patch" >>"%OUT_DIR%\diff.patch" || goto git_fail
    del /q "%OUT_DIR%\untracked-item.patch" || goto git_fail
    git -c diff.autoRefreshIndex=false -c core.quotepath=false diff --stat --no-index -- NUL "%%F" >>"%OUT_DIR%\stat.txt" 2>>"%GIT_WARNINGS%"
    if errorlevel 2 goto git_fail
)

rem Whitespace diagnostics are informational: do not discard a useful diff because of them.
set "CHECK_COMMAND_ERROR=0"
git -c diff.autoRefreshIndex=false -c core.quotepath=false -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check HEAD -- . >"%OUT_DIR%\diff-check.txt" 2>>"%GIT_WARNINGS%"
rem --check: 2 для пробелов; --no-index добавляет 1 за различия (итого 3).
if errorlevel 3 set "CHECK_COMMAND_ERROR=1"
if errorlevel 1 if not errorlevel 2 set "CHECK_COMMAND_ERROR=1"

for /f "usebackq eol=| delims=" %%F in ("%UNTRACKED_PATHS%") do (
    git -c diff.autoRefreshIndex=false -c core.quotepath=false -c core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol diff --check --no-index -- NUL "%%F" >>"%OUT_DIR%\diff-check.txt" 2>>"%GIT_WARNINGS%"
    if errorlevel 4 set "CHECK_COMMAND_ERROR=1"
    if not exist "%%F" set "CHECK_COMMAND_ERROR=1"
)

set "CHECK_WHITESPACE=0"
for %%F in ("%OUT_DIR%\diff-check.txt") do if %%~zF GTR 0 set "CHECK_WHITESPACE=1"
set "CHECK_RESULT=%CHECK_WHITESPACE%"
if "%CHECK_COMMAND_ERROR%"=="1" set "CHECK_RESULT=1"

rem The Markdown inventory is path-only and includes ignored, generated and private names.
rem Do not silently produce a truncated inventory or replace a valid previous diff.zip.
powershell -NoProfile -ExecutionPolicy Bypass -File "%PROJECT_ROOT%\scripts\write_worktree_tree.ps1" -Root "%PROJECT_ROOT%" -Output "%TREE_INDEX%"
if errorlevel 1 (
    echo [ERROR] %L_CAPTURE_TREE_FAILED%
    echo [INFO] %L_CAPTURE_PREVIOUS%
    echo [INFO] %L_CAPTURE_TREE_HINT%
    echo [INFO] %L_CAPTURE_DIAG% "%OUT_DIR%"
    exit /b 1
)
if not exist "%TREE_INDEX%" (
    echo [ERROR] %L_CAPTURE_NO_TREE%
    exit /b 1
)

(
    echo routerFW worktree diff bundle
    echo.
    echo Baseline commit: %HEAD_COMMIT%
    echo Branch: see branch.txt
    echo.
    echo Included:
    echo - Tracked changes relative to HEAD, including staged and unstaged edits.
    echo - Untracked files that are not excluded by Git ignore rules.
    echo - Binary patch data where Git supports binary diffs.
    echo - Git status, statistics, whitespace diagnostics and warnings.
    echo - WORKTREE_TREE.md: full path-only tree of folders and files, including ignored/generated paths except root .git.
    echo.
    echo Not included:
    echo - Contents of Git-ignored/generated/private files; only their NAMES appear in WORKTREE_TREE.md.
    echo - Contents of nested submodule working trees; submodule pointer state may appear in the patch.
    echo - Git repository history and object database.
    echo - Large tracked Git LFS objects may be represented by pointer diffs; attach separately if needed.
    echo.
    echo The tree inventory is NOT an atomic filesystem snapshot; changing files can affect results.
    echo Review the patch, status and path inventory before sharing this archive.
    echo It may contain credentials, tokens, private profile values, local paths or other sensitive data.
    echo The script does not modify source files or the real Git index; it creates ignored output files only.
) >"%OUT_DIR%\README.txt"

if not exist "%GIT_WARNINGS%" type nul >"%GIT_WARNINGS%"

rem Create and verify a new ZIP using literal paths, then publish the alias.
powershell -NoProfile -ExecutionPolicy Bypass -File "%PROJECT_ROOT%\scripts\publish_worktree_diff.ps1" -SourceDir "%OUT_DIR%" -Temporary "%TEMP_ARCHIVE%" -Fresh "%FRESH_ARCHIVE%" -Latest "%LATEST_ARCHIVE%"
if errorlevel 3 (
    echo [ERROR] %L_CAPTURE_ZIP_FAILED%
    echo [INFO] %L_CAPTURE_PREVIOUS%
    echo [INFO] %L_CAPTURE_DIAG% "%OUT_DIR%"
    if exist "%TEMP_ARCHIVE%" del /q "%TEMP_ARCHIVE%" >nul 2>nul
    exit /b 1
)
if errorlevel 2 (
    echo [ERROR] %L_CAPTURE_ZIP_BAD%
    echo [INFO] %L_CAPTURE_PREVIOUS%
    echo [INFO] %L_CAPTURE_DIAG% "%OUT_DIR%"
    exit /b 1
)
if errorlevel 1 (
    echo [ERROR] %L_CAPTURE_REPLACE% "%LATEST_ARCHIVE%"
    if exist "%FRESH_ARCHIVE%" (
        call :show_fresh_archive
    ) else (
        echo [INFO] %L_CAPTURE_NO_FRESH%
    )
    exit /b 1
)

set "DIFF_BYTES=0"
for %%F in ("%OUT_DIR%\diff.patch") do set "DIFF_BYTES=%%~zF"
set "ARCHIVE_BYTES=0"
for %%F in ("%FRESH_ARCHIVE%") do set "ARCHIVE_BYTES=%%~zF"

echo.
echo ========================================
echo  %L_CAPTURE_DONE%
echo ========================================
echo HEAD: %HEAD_COMMIT%
echo %L_CAPTURE_BRANCH% "%OUT_DIR%\branch.txt"
echo %L_CAPTURE_CHANGED% %WORKTREE_FILES%
echo %L_CAPTURE_UNTRACKED% %UNTRACKED_FILES%
echo %L_CAPTURE_PATCH_SIZE% %DIFF_BYTES% %L_CAPTURE_BYTES%
echo %L_CAPTURE_ZIP_SIZE% %ARCHIVE_BYTES% %L_CAPTURE_BYTES%
echo %L_CAPTURE_DIAG% %OUT_DIR%
echo %L_CAPTURE_TREE_PATH%
echo %L_CAPTURE_ALIAS% "%LATEST_ARCHIVE%"
call :show_fresh_archive
if errorlevel 1 exit /b 1
if "%CHECK_RESULT%"=="0" (
    echo git diff --check: PASS
) else (
    if "%CHECK_WHITESPACE%"=="1" (
        echo [WARN] %L_CAPTURE_WHITESPACE%
        powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Content -LiteralPath (Join-Path $env:OUT_DIR 'diff-check.txt') -TotalCount 10 | ForEach-Object { Write-Host ('  ' + $_) }"
        echo [INFO] %L_CAPTURE_NOTES% "%OUT_DIR%\diff-check.txt"
    )
    if "%CHECK_COMMAND_ERROR%"=="1" echo [WARN] %L_CAPTURE_CHECK_FAILED%
)
for %%W in ("%GIT_WARNINGS%") do if %%~zW GTR 0 echo [WARN] %L_CAPTURE_GIT_WARN% "%GIT_WARNINGS%"
echo.
echo %L_CAPTURE_REVIEW%
echo [INFO] %L_CAPTURE_PRIVATE%
echo %L_CAPTURE_INDEX_UNCHANGED%
exit /b 0

:git_fail
set "RESULT=%ERRORLEVEL%"
if "%RESULT%"=="0" set "RESULT=1"
echo [ERROR] %L_CAPTURE_GIT_FAILED% %RESULT%
echo [INFO] %L_CAPTURE_DIAG% "%OUT_DIR%"
exit /b %RESULT%

:show_fresh_archive
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $stream=[IO.File]::OpenRead($env:FRESH_ARCHIVE); try { $h=[Security.Cryptography.SHA256]::Create(); try { $sha=[BitConverter]::ToString($h.ComputeHash($stream)).Replace('-','') } finally { $h.Dispose() } } finally { $stream.Dispose() }; Write-Host (($env:L_CAPTURE_SHARE + ' ') + $env:FRESH_ARCHIVE) -ForegroundColor Green; [Console]::WriteLine('SHA256: ' + $sha)"
exit /b %ERRORLEVEL%

:confirm_overwrite
powershell -NoProfile -ExecutionPolicy Bypass -Command "if (-not [Console]::IsOutputRedirected) { . '.\system\lang\helper.ps1'; Show-RouterFwFrame 'diff.zip' $env:CAPTURE_LANG }; while ($true) { [Console]::Write($env:L_CAPTURE_OVERWRITE + ': '); $reply = [Console]::ReadLine(); if ($null -eq $reply) { exit 1 }; $reply = $reply.Trim(); if ($reply -eq '' -or $reply -ieq 'Y') { exit 0 }; if ($reply -ieq 'N') { exit 1 }; [Console]::WriteLine($env:L_CAPTURE_YES_NO) }"
exit /b %ERRORLEVEL%
