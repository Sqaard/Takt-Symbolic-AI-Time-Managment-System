@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" app.py --open
    goto done
)
where py >nul 2>nul
if errorlevel 1 (
    python app.py --open
) else (
    py -3 app.py --open
)
:done
pause
