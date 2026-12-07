@echo off
rem Bootstrap errors must be readable even when the optional Python runtime is absent.
setlocal EnableExtensions DisableDelayedExpansion
set "CLI_BOOT_BASE=%~dp0"
setlocal EnableDelayedExpansion
set "CLI_BOOT_LANG="
for %%E in (SYS_LANG ROUTERFW_LANG LC_ALL LC_MESSAGES LANG) do if not defined CLI_BOOT_LANG (
    set "CLI_BOOT_CANDIDATE=!%%E!"
    for %%L in (RU EN FA ZH) do (
        if /i "!CLI_BOOT_CANDIDATE!"=="%%L" set "CLI_BOOT_LANG=%%L"
        for %%D in (- _ . @) do if /i "!CLI_BOOT_CANDIDATE:~0,3!"=="%%L%%D" set "CLI_BOOT_LANG=%%L"
    )
)
if not defined CLI_BOOT_LANG set "CLI_BOOT_LANG=RU"
for %%L in (RU EN FA ZH) do if /i "%~2"=="%%L" set "CLI_BOOT_LANG=%%L"
set "CLI_BOOT_CATALOG="
for %%L in (ru en fa zh) do if /i "!CLI_BOOT_LANG!"=="%%L" set "CLI_BOOT_CATALOG=!CLI_BOOT_BASE!cli.%%L.env"
set "CLI_BOOT_MESSAGE="
if exist "!CLI_BOOT_CATALOG!" for /f "usebackq tokens=1,* delims== eol=#" %%I in ("!CLI_BOOT_CATALOG!") do (
    if "%%I"=="%~1" set "CLI_BOOT_MESSAGE=%%J"
)
if not defined CLI_BOOT_MESSAGE set "CLI_BOOT_MESSAGE=routerFW:bootstrap:%~1"
1>&2 echo([ERROR] !CLI_BOOT_MESSAGE!
exit /b 1
