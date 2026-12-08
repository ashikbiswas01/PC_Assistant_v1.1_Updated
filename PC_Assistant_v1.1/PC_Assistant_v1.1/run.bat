@echo off
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul 2>&1

if not exist "%~dp0main.py" (
    echo.
    echo  [ERROR] main.py not found in this folder:
    echo          %~dp0
    echo.
    echo  Fix: Open the folder that contains main.py
    echo       then run setup.bat or run.bat from THERE.
    echo  Do not use a nested extra folder.
    echo.
    pause
    exit /b 1
)

title PC Assistant v1.1 (Ashik Biswas)
color 0B

echo.
echo  ========================================================
echo    Ashik's Project  v1.1
echo    PC Assistant
echo    Publisher: Ashik Biswas
echo  ========================================================
echo.

REM ---- Optional password ----
if /I "%SKIP_PASS%"=="1" goto AFTER_PASS
set "APP_PASS=ashik01"
set /p "USER_PASS=  Password (Enter = skip if trusted PC): "
if "!USER_PASS!"=="" goto AFTER_PASS
if /I not "!USER_PASS!"=="!APP_PASS!" (
    echo.
    echo  [ERROR] Wrong password.
    pause
    exit /b 1
)
echo  [OK] Password accepted.
echo.
:AFTER_PASS

REM First run -> full setup
if not exist "venv\Scripts\python.exe" (
    echo  [!] First run - full auto setup starting...
    echo.
    call "%~dp0setup.bat"
    exit /b %ERRORLEVEL%
)

if not exist ".env" (
    if exist ".env.example" copy ".env.example" ".env" >nul
)
if not exist "logs" mkdir logs
if not exist "data" mkdir data

REM Keep single startup entry fresh
call :INSTALL_STARTUP

set "VENV_PY=%~dp0venv\Scripts\python.exe"
if not exist "!VENV_PY!" (
    echo  [ERROR] venv missing. Running setup...
    call "%~dp0setup.bat"
    exit /b %ERRORLEVEL%
)

set "INPUT_NAME=PC Assistant"
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /B /I "ASSISTANT_NAME=" ".env" 2^>nul`) do (
    set "INPUT_NAME=%%B"
)
if "!INPUT_NAME!"=="" set "INPUT_NAME=PC Assistant"

echo  [OK] Starting !INPUT_NAME! ...
echo       Wake word : !INPUT_NAME!
echo       Dashboard : Ctrl+A
echo       Phone QR  : voice "open remote" or dashboard
echo       Stop      : Ctrl+C
echo.

if not exist "!VENV_PY!" (
    echo  [ERROR] Python venv not found: !VENV_PY!
    echo          Run setup.bat first.
    pause
    exit /b 1
)
REM Never launch main.py by association (Notepad). Always use python.exe:
"!VENV_PY!" -u "%~dp0main.py"
set "EXITCODE=!ERRORLEVEL!"

echo.
if not "!EXITCODE!"=="0" (
    echo  [ERROR] Exited with code !EXITCODE!
    echo          Check the logs folder.
) else (
    echo  Assistant stopped.
)
echo.
pause
endlocal
exit /b %EXITCODE%

:INSTALL_STARTUP
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "APP_DIR=%~dp0"
set "APP_DIR=!APP_DIR:~0,-1!"

if exist "!STARTUP_DIR!\PC_Assistant.vbs" del /f /q "!STARTUP_DIR!\PC_Assistant.vbs" >nul 2>&1
if exist "!STARTUP_DIR!\start_hidden.vbs" del /f /q "!STARTUP_DIR!\start_hidden.vbs" >nul 2>&1
if exist "!STARTUP_DIR!\JARVIS.vbs" del /f /q "!STARTUP_DIR!\JARVIS.vbs" >nul 2>&1
if exist "!STARTUP_DIR!\JARVIS_hidden.vbs" del /f /q "!STARTUP_DIR!\JARVIS_hidden.vbs" >nul 2>&1
if exist "!STARTUP_DIR!\Ashiks_Project.vbs" del /f /q "!STARTUP_DIR!\Ashiks_Project.vbs" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PC_Assistant" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PC_Assistant_Hidden" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "JARVIS" /f >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "Ashiks_Project" /f >nul 2>&1

set "VBS_APP=!APP_DIR!\PC_Assistant_startup.vbs"
(
    echo Set sh = CreateObject^("WScript.Shell"^)
    echo Set fso = CreateObject^("Scripting.FileSystemObject"^)
    echo appDir = "!APP_DIR!"
    echo sh.CurrentDirectory = appDir
    echo py = appDir ^& "\venv\Scripts\python.exe"
    echo mainPy = appDir ^& "\main.py"
    echo If fso.FileExists^(py^) And fso.FileExists^(mainPy^) Then
    echo   sh.Run """" ^& py ^& """ """ ^& mainPy ^& """", 1, False
    echo End If
) > "!VBS_APP!"

reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v "PC_Assistant" /t REG_SZ /d "wscript.exe //nologo \"!VBS_APP!\"" /f >nul 2>&1
goto :eof
