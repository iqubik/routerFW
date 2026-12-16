@echo off
rem file: package_source_zip.bat
chcp 65001 >nul
rem Optional routerFW source-tree export. Requires the repository Python runtime.
rem Python handles [Y/n], ZIP verification, SOURCE_TREE_INDEX and green path.
setlocal EnableExtensions DisableDelayedExpansion
for %%P in ("%~dp0..") do set "PROJECT_ROOT=%%~fP"

if not exist "%~dp0package_source_zip.py" (
    set "CLI_BOOT_KEY=cli_boot_no_exporter"
    goto CLI_BOOT_FAILURE
)

call "%~dp0python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE (
    set "CLI_BOOT_KEY=cli_boot_no_python"
    goto CLI_BOOT_FAILURE
)
"%ROUTERFW_PYTHON_EXE%" -B -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
if errorlevel 1 (
    set "CLI_BOOT_KEY=cli_boot_old_python"
    goto CLI_BOOT_FAILURE
)

"%ROUTERFW_PYTHON_EXE%" -B "%~dp0package_source_zip.py" --root "%PROJECT_ROOT%" %*
exit /b %ERRORLEVEL%

:CLI_BOOT_FAILURE
setlocal EnableExtensions DisableDelayedExpansion
set "CLI_BOOT_ARG="
set "CLI_BOOT_EXPECT="
:CLI_BOOT_SCAN
if "%~1"=="" goto CLI_BOOT_PRINT
set "CLI_BOOT_TOKEN=%~1"
setlocal EnableDelayedExpansion
if "!CLI_BOOT_TOKEN!"=="--" (
    endlocal
    goto CLI_BOOT_PRINT
)
set "CLI_BOOT_FOUND="
if /i "!CLI_BOOT_TOKEN:~0,7!"=="--lang=" set "CLI_BOOT_FOUND=!CLI_BOOT_TOKEN:~7!"
if defined CLI_BOOT_EXPECT set "CLI_BOOT_FOUND=!CLI_BOOT_TOKEN!"
set "CLI_BOOT_VALID="
for %%L in (RU EN FA ZH) do if /i "!CLI_BOOT_FOUND!"=="%%L" set "CLI_BOOT_VALID=%%L"
set "CLI_BOOT_NEXT="
if /i "!CLI_BOOT_TOKEN!"=="--lang" set "CLI_BOOT_NEXT=1"
rem Transfer both values before the temporary scope is lost. cmd may split --lang=XX at =.
endlocal & set "CLI_BOOT_EXPECT=%CLI_BOOT_NEXT%" & if not "%CLI_BOOT_VALID%"=="" set "CLI_BOOT_ARG=%CLI_BOOT_VALID%"
shift
goto CLI_BOOT_SCAN
:CLI_BOOT_PRINT
if exist "%PROJECT_ROOT%\system\lang\cli_bootstrap.bat" (
    call "%PROJECT_ROOT%\system\lang\cli_bootstrap.bat" "%CLI_BOOT_KEY%" "%CLI_BOOT_ARG%"
) else (
    1>&2 echo([ERROR] routerFW:bootstrap:%CLI_BOOT_KEY%
)
exit /b 1
