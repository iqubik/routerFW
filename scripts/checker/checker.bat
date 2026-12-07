@echo off
rem file: checker.bat
setlocal EnableExtensions DisableDelayedExpansion
call "%~dp0..\python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE goto CHECKER_NO_PYTHON
pushd "%~dp0" || exit /b 2
"%ROUTERFW_PYTHON_EXE%" -B "%~dp0checker.py" %*
set "CHECKER_STATUS=%ERRORLEVEL%"
popd
exit /b %CHECKER_STATUS%

:CHECKER_NO_PYTHON
chcp 65001 >nul
set "CHECKER_LANG=%SYS_LANG%"
if not defined CHECKER_LANG set "CHECKER_LANG=%ROUTERFW_LANG%"
if /i "%~1"=="--lang" set "CHECKER_LANG=%~2"
for %%L in (ru en fa zh) do if /i "%~1"=="--lang=%%L" set "CHECKER_LANG=%%L"
set "CHECKER_CATALOG=%~dp0..\..\system\lang\checker.ru.env"
for %%L in (ru en fa zh) do if /i "%CHECKER_LANG%"=="%%L" set "CHECKER_CATALOG=%~dp0..\..\system\lang\checker.%%L.env"
set "CHECKER_PYTHON_MISSING="
if exist "%CHECKER_CATALOG%" for /f "usebackq tokens=1,* delims==" %%K in ("%CHECKER_CATALOG%") do if "%%K"=="checker_python_missing" set "CHECKER_PYTHON_MISSING=%%L"
if not defined CHECKER_PYTHON_MISSING (
    echo [i18n] "%CHECKER_CATALOG%" 1>&2
) else (
    echo [ERROR] %CHECKER_PYTHON_MISSING% 1>&2
)
exit /b 2
