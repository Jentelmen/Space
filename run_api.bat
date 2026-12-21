@echo off
chcp 65001 >nul
setlocal
set "PYTHONUTF8=1"

cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Virtual environment not found: "%PYTHON_EXE%"
    pause
    exit /b 1
)

echo ============================================================
echo        SpaceMonitor Backend REST API (Port 8000)
echo ============================================================
echo  API URL:       http://127.0.0.1:8000
echo  Swagger Docs:  http://127.0.0.1:8000/docs
echo  Error Log:     logs\errors.log
echo  Press Ctrl+C or close this window to stop.
echo ============================================================
echo.

"%PYTHON_EXE%" -m app.main api --host 127.0.0.1 --port 8000
pause
endlocal
