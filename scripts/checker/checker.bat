@echo off
rem file: checker.bat
setlocal EnableExtensions DisableDelayedExpansion
call "%~dp0..\python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE (
    echo [ERROR] Repository Python runtime is missing or invalid. 1>&2
    exit /b 2
)
pushd "%~dp0" || exit /b 2
"%ROUTERFW_PYTHON_EXE%" -B "%~dp0checker.py" %*
set "CHECKER_STATUS=%ERRORLEVEL%"
popd
exit /b %CHECKER_STATUS%
