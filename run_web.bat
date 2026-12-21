@echo off
setlocal

cd /d "%~dp0"

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found: "%~dp0.venv\Scripts\python.exe"
    pause
    exit /b 1
)

echo ============================================================
echo     SpaceMonitor - Starting Backend API + Frontend Site
echo ============================================================
echo  1) Backend REST API -^> http://127.0.0.1:8000
echo  2) Frontend Website -^> http://127.0.0.1:3000
echo ============================================================

start "SpaceMonitor Backend API (8000)" cmd /k call "%~dp0run_api.bat"
timeout /t 2 /nobreak >nul
start "SpaceMonitor Frontend Website (3000)" cmd /k call "%~dp0run_frontend.bat"

endlocal
