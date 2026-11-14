@echo off
setlocal
set "REPO_ROOT=%~dp0.."
for %%I in ("%REPO_ROOT%") do set "REPO_ROOT=%%~fI"
set "PYTHON=%REPO_ROOT%\tools\runtime\python313\python.exe"
if not exist "%PYTHON%" (
    echo ERROR: repository Python runtime not found: tools\runtime\python313\python.exe 1>&2
    exit /b 2
)
"%PYTHON%" -B "%REPO_ROOT%\scripts\acceptance.py" %*
exit /b %ERRORLEVEL%
