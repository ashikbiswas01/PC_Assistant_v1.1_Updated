@echo off
REM ============================================================
REM  Ashik's Project v1.1 - Safe launcher (cmd)
REM  Publisher: Ashik Biswas
REM  Double-click this if .exe opens Notepad by mistake.
REM ============================================================
setlocal EnableExtensions
cd /d "%~dp0"

if not exist "main.py" (
    echo.
    echo  [ERROR] main.py not found here:
    echo          %~dp0
    echo  Unzip so that main.py, setup.bat, run.bat are in SAME folder.
    echo.
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    if exist "setup.bat" (
        call "%~dp0setup.bat"
        exit /b %ERRORLEVEL%
    )
    echo  [ERROR] setup.bat missing.
    pause
    exit /b 1
)

if exist "run.bat" (
    call "%~dp0run.bat"
    exit /b %ERRORLEVEL%
)

echo  [ERROR] run.bat missing.
pause
exit /b 1
