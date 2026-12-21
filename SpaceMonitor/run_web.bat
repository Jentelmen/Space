@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [ERROR] Virtual environment not found: "%PYTHON_EXE%"
    pause
    exit /b 1
)

echo ============================================================
echo        SpaceMonitor Web - Локальный запуск сайта
echo ============================================================
echo  Адрес сайта:   http://127.0.0.1:8000
echo  Swagger API:   http://127.0.0.1:8000/docs
echo  Для остановки закройте окно или нажмите Ctrl+C
echo ============================================================
echo.

"%PYTHON_EXE%" -m app.main web --host 127.0.0.1 --port 8000 --open-browser
pause
endlocal
