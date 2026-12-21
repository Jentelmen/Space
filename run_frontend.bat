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
echo        SpaceMonitor Frontend Website (Port 3000)
echo ============================================================
echo  Website URL:   http://127.0.0.1:3000
echo  Backend API:   http://127.0.0.1:8000
echo  Press Ctrl+C or close this window to stop.
echo ============================================================
echo.

"%PYTHON_EXE%" "%~dp0frontend\serve.py" --host 127.0.0.1 --port 3000 --api-url http://127.0.0.1:8000 --open-browser
pause
endlocal
