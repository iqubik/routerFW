@echo off
setlocal

call "%~dp0python_runtime.bat"
if not defined ROUTERFW_PYTHON_EXE (
    echo [ERROR] Repository Python runtime is missing or invalid.
    exit /b 1
)

"%ROUTERFW_PYTHON_EXE%" -B "%~dp0audit_firmware.py" %*
exit /b %ERRORLEVEL%
