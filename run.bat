@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "PYTHONUTF8=1"

cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Virtual environment not found: "%PYTHON_EXE%"
    echo Create it first: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

if not "%~1"=="" (
    "%PYTHON_EXE%" -m app.main %*
    exit /b %ERRORLEVEL%
)

:menu
cls
echo ============================================================
echo                   SpaceMonitor - Launcher
echo ============================================================
echo  [1] Update data (NASA API + Wikipedia)
echo  [2] Show asteroids from DB
echo  [3] Show space launches from DB
echo  [4] Add asteroid manually
echo  [5] Run analytics summary
echo  [6] Build 3 PNG charts and open reports\
echo  [7] Export all data to CSV and JSON
echo  [8] Check approach notifications (dry-run)
echo  [9] Run pytest with coverage
echo  [A] Start Backend API only (http://127.0.0.1:8000)
echo  [F] Start Frontend site only (http://127.0.0.1:3000)
echo  [W] Start BOTH Backend API + Frontend site
echo  [0] Exit
echo ============================================================
set "choice="
set /p "choice=Select option (0-9, A, F, W): "

if "%choice%"=="1" goto opt_update
if "%choice%"=="2" goto opt_asteroids
if "%choice%"=="3" goto opt_launches
if "%choice%"=="4" goto opt_add
if "%choice%"=="5" goto opt_analyze
if "%choice%"=="6" goto opt_report
if "%choice%"=="7" goto opt_export
if "%choice%"=="8" goto opt_notify
if "%choice%"=="9" goto opt_tests
if /i "%choice%"=="a" goto opt_api
if /i "%choice%"=="f" goto opt_frontend
if /i "%choice%"=="w" goto opt_web
if "%choice%"=="0" goto opt_exit

echo.
echo Invalid option. Try again.
pause
goto menu

:opt_update
echo.
set "sdate="
set "edate="
set /p "sdate=Start date YYYY-MM-DD (Enter = default): "
set /p "edate=End date   YYYY-MM-DD (Enter = default): "
set "ARGS=update"
if not "%sdate%"=="" set "ARGS=!ARGS! --start-date %sdate%"
if not "%edate%"=="" set "ARGS=!ARGS! --end-date %edate%"
echo.
"%PYTHON_EXE%" -m app.main !ARGS!
echo.
pause
goto menu

:opt_asteroids
echo.
"%PYTHON_EXE%" -m app.main asteroids --limit 30
echo.
pause
goto menu

:opt_launches
echo.
"%PYTHON_EXE%" -m app.main launches --limit 30
echo.
pause
goto menu

:opt_add
echo.
set "nid="
set "aname="
set "dmin="
set "dmax="
set "haz="
set "apdate="
set "dist="
set "vel="
set /p "nid=NASA ID (e.g. 99942): "
set /p "aname=Asteroid name (e.g. 99942 Apophis): "
set /p "dmin=Min diameter km (Enter to skip): "
set /p "dmax=Max diameter km (Enter to skip): "
set /p "haz=Potentially hazardous? (y/n): "
set /p "apdate=Approach date YYYY-MM-DD (Enter to skip): "
set "ARGS=add-asteroid --nasa-id "!nid!" --name "!aname!""
if not "!dmin!"=="" set "ARGS=!ARGS! --diameter-min !dmin!"
if not "!dmax!"=="" set "ARGS=!ARGS! --diameter-max !dmax!"
if /i "!haz!"=="y" set "ARGS=!ARGS! --hazardous"
if not "!apdate!"=="" (
    set /p "dist=Miss distance km (> 0): "
    set /p "vel=Velocity km/s (e.g. 7.42): "
    set "ARGS=!ARGS! --approach-date !apdate! --distance-km !dist!"
    if not "!vel!"=="" set "ARGS=!ARGS! --velocity-km-s !vel!"
)
echo.
"%PYTHON_EXE%" -m app.main !ARGS!
echo.
pause
goto menu

:opt_analyze
echo.
"%PYTHON_EXE%" -m app.main analyze
echo.
pause
goto menu

:opt_report
echo.
"%PYTHON_EXE%" -m app.main report
echo.
if exist "%~dp0reports" start "" explorer "%~dp0reports"
pause
goto menu

:opt_export
echo.
"%PYTHON_EXE%" -m app.main export --entity all --format csv --output reports
"%PYTHON_EXE%" -m app.main export --entity all --format json --output reports
echo.
pause
goto menu

:opt_notify
echo.
"%PYTHON_EXE%" -m app.main notify --dry-run
echo.
pause
goto menu

:opt_tests
echo.
"%PYTHON_EXE%" -m pytest --cov=app --cov-report=term-missing -v
echo.
pause
goto menu

:opt_api
echo.
call "%~dp0run_api.bat"
goto menu

:opt_frontend
echo.
call "%~dp0run_frontend.bat"
goto menu

:opt_web
echo.
call "%~dp0run_web.bat"
goto menu

:opt_exit
endlocal
exit /b 0
