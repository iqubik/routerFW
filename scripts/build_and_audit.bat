@echo off
rem file: build_and_audit.bat
setlocal EnableExtensions DisableDelayedExpansion
call "%~dp0python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE (
    echo [ERROR] Repository Python runtime is missing or invalid. 1>&2
    exit /b 2
)
"%ROUTERFW_PYTHON_EXE%" -B "%~dp0build_and_audit.py" %*
exit /b %ERRORLEVEL%
