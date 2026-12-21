@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion

cd /d "%~dp0"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
    echo [ERROR] Virtual environment not found: "%PYTHON_EXE%"
    echo Create it first: python -m venv .venv ^&^& .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)

:: If arguments were passed (e.g. run.bat analyze), run CLI directly
if not "%~1"=="" (
    "%PYTHON_EXE%" -m app.main %*
    exit /b %ERRORLEVEL%
)

:menu
cls
echo ============================================================
echo                  SpaceMonitor - Меню запуска
echo ============================================================
echo  [1] Обновить данные из NASA API и Wikipedia
echo  [2] Просмотреть астероиды в базе
echo  [3] Просмотреть космические запуски в базе
echo  [4] Добавить астероид вручную
echo  [5] Запустить аналитику (сводка)
echo  [6] Построить 3 графика и открыть папку reports\
echo  [7] Экспортировать все данные в CSV и JSON
echo  [8] Проверить уведомления о сближениях (dry-run)
echo  [9] Запустить тесты pytest с проверкой покрытия
echo  [W] Запустить локальный веб-сайт (http://127.0.0.1:8000)
echo  [0] Выход
echo ============================================================
set "choice="
set /p "choice=Выберите действие (0-9, W): "

if "%choice%"=="1" goto opt_update
if "%choice%"=="2" goto opt_asteroids
if "%choice%"=="3" goto opt_launches
if "%choice%"=="4" goto opt_add
if "%choice%"=="5" goto opt_analyze
if "%choice%"=="6" goto opt_report
if "%choice%"=="7" goto opt_export
if "%choice%"=="8" goto opt_notify
if "%choice%"=="9" goto opt_tests
if /i "%choice%"=="w" goto opt_web
if "%choice%"=="0" goto opt_exit

echo.
echo Некорректный выбор. Попробуйте снова.
pause
goto menu

:opt_update
echo.
set "sdate="
set "edate="
set /p "sdate=Начальная дата YYYY-MM-DD (Enter = по умолчанию): "
set /p "edate=Конечная дата YYYY-MM-DD  (Enter = по умолчанию): "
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
set /p "nid=NASA ID (например, 99942): "
set /p "aname=Название астероида (например, 99942 Apophis): "
set /p "dmin=Мин. диаметр в км (Enter пропустить): "
set /p "dmax=Макс. диаметр в км (Enter пропустить): "
set /p "haz=Потенциально опасен? (y/n): "
set /p "apdate=Дата сближения YYYY-MM-DD (Enter пропустить): "
set "ARGS=add-asteroid --nasa-id "!nid!" --name "!aname!""
if not "!dmin!"=="" set "ARGS=!ARGS! --diameter-min !dmin!"
if not "!dmax!"=="" set "ARGS=!ARGS! --diameter-max !dmax!"
if /i "!haz!"=="y" set "ARGS=!ARGS! --hazardous"
if not "!apdate!"=="" (
    set /p "dist=Дистанция сближения в км (обязательно > 0): "
    set /p "vel=Скорость в км/с (например, 7.42): "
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

:opt_web
echo.
"%PYTHON_EXE%" -m app.main web --host 127.0.0.1 --port 8000 --open-browser
echo.
pause
goto menu

:opt_exit
endlocal
exit /b 0
