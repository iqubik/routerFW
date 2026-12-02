@echo off
rem file: validate_build.bat
setlocal EnableExtensions DisableDelayedExpansion
call "%~dp0python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE (
    echo [ERROR] Repository Python runtime is missing or invalid. 1>&2
    exit /b 2
)
"%ROUTERFW_PYTHON_EXE%" -B "%~dp0validate_build.py" %*
exit /b %ERRORLEVEL%
