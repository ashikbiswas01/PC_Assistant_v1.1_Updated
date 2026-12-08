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

title PC Assistant v1.1 - Setup (Ashik Biswas)
color 0B

echo.
echo  ========================================================
echo    Ashik's Project  v1.1
echo    PC Assistant - Full Auto Setup
echo    Publisher: Ashik Biswas
echo  ========================================================
echo.
echo  Ei script Python 3.12.15 auto-install korbe (jodi na thake),
echo  venv banabe, packages install korbe, config nibe, tarpor start.
echo.

REM ---- Optional password (skip if SKIP_PASS=1) ----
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

REM ============================================================
REM Detect architecture (AMD64 / x86 / ARM64)
REM ============================================================
set "ARCH=amd64"
set "PY_ARCH_LABEL=64-bit"
if /I "%PROCESSOR_ARCHITECTURE%"=="x86" (
    if not defined PROCESSOR_ARCHITEW6432 (
        set "ARCH=win32"
        set "PY_ARCH_LABEL=32-bit"
    )
)
if /I "%PROCESSOR_ARCHITECTURE%"=="ARM64" (
    set "ARCH=arm64"
    set "PY_ARCH_LABEL=ARM64"
)
echo  [i] PC architecture: %PROCESSOR_ARCHITECTURE%  ^(%PY_ARCH_LABEL%^)
echo.

REM ============================================================
REM Find existing Python 3.10+
REM ============================================================
set "PY="
set "PY_CMD="

where python >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%i in ('where python 2^>nul') do (
        if not defined PY (
            "%%i" -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" 2>nul
            if not errorlevel 1 set "PY=%%i"
        )
    )
)

if not defined PY (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" 2>nul
        if not errorlevel 1 (
            set "PY=py"
            set "PY_CMD=py -3.12"
        ) else (
            py -3 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" 2>nul
            if not errorlevel 1 (
                set "PY=py"
                set "PY_CMD=py -3"
            )
        )
    )
)

REM Common install paths
if not defined PY if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set "PY=%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python311\python.exe" set "PY=%LocalAppData%\Programs\Python\Python311\python.exe"
if not defined PY if exist "%ProgramFiles%\Python312\python.exe" set "PY=%ProgramFiles%\Python312\python.exe"
if not defined PY if exist "%ProgramFiles(x86)%\Python312-32\python.exe" set "PY=%ProgramFiles(x86)%\Python312-32\python.exe"

if defined PY (
    if not defined PY_CMD set "PY_CMD=!PY!"
    echo  [OK] Python already found:
    !PY_CMD! --version 2>nul
    echo.
    goto HAVE_PYTHON
)

echo  [!] Python not found - installing Python 3.12.15 automatically...
echo.

REM ============================================================
REM 1) winget (best on Win10/11)
REM ============================================================
where winget >nul 2>&1
if not errorlevel 1 (
    echo  [..] winget diye Python 3.12 install...
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements --silent --disable-interactivity
    if not errorlevel 1 (
        echo  [OK] winget install done.
        call :REFRESH_PATH
        goto FIND_AFTER_INSTALL
    )
    echo  [!] winget failed - direct download try korchi...
    echo.
)

REM ============================================================
REM 2) Official python.org silent installer (3.12.15)
REM ============================================================
set "PY_VER=3.12.15"
if /I "!ARCH!"=="win32" (
    set "PY_URL=https://www.python.org/ftp/python/!PY_VER!/python-!PY_VER!.exe"
) else if /I "!ARCH!"=="arm64" (
    set "PY_URL=https://www.python.org/ftp/python/!PY_VER!/python-!PY_VER!-arm64.exe"
) else (
    set "PY_URL=https://www.python.org/ftp/python/!PY_VER!/python-!PY_VER!-amd64.exe"
)

set "PY_INSTALLER=%TEMP%\pc_assistant_python_!PY_VER!.exe"
echo  [..] Downloading Python !PY_VER! ^(!PY_ARCH_LABEL!^)...
echo      !PY_URL!
echo.

if exist "!PY_INSTALLER!" del /f /q "!PY_INSTALLER!" >nul 2>&1

set "DL_OK=0"
where curl >nul 2>&1
if not errorlevel 1 (
    curl -L --retry 5 --retry-delay 2 --connect-timeout 30 -o "!PY_INSTALLER!" "!PY_URL!"
    if not errorlevel 1 if exist "!PY_INSTALLER!" set "DL_OK=1"
)
if "!DL_OK!"=="0" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri '!PY_URL!' -OutFile '!PY_INSTALLER!' -UseBasicParsing -TimeoutSec 120 } catch { exit 1 }"
    if not errorlevel 1 if exist "!PY_INSTALLER!" set "DL_OK=1"
)
if "!DL_OK!"=="0" (
    bitsadmin /transfer PCAssistantPython /download /priority foreground "!PY_URL!" "!PY_INSTALLER!" >nul 2>&1
    if exist "!PY_INSTALLER!" set "DL_OK=1"
)

if "!DL_OK!"=="0" (
    echo  [ERROR] Python download failed.
    echo          Internet check koro, then abar try koro.
    echo          Manual: https://www.python.org/downloads/release/python-31215/
    echo          Install e "Add python.exe to PATH" tick dibe.
    echo.
    pause
    exit /b 1
)

for %%A in ("!PY_INSTALLER!") do set "PY_SIZE=%%~zA"
if !PY_SIZE! LSS 1000000 (
    echo  [ERROR] Download incomplete ^(size=!PY_SIZE!^). Retry later.
    del /f /q "!PY_INSTALLER!" >nul 2>&1
    pause
    exit /b 1
)

echo  [OK] Download complete ^(!PY_SIZE! bytes^).
echo  [..] Silent install ^(1-3 minutes, wait...^)...
echo.

REM Per-user install + PATH + launcher - works without admin on most PCs
"!PY_INSTALLER!" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0 Include_launcher=1 Include_pip=1 SimpleInstall=1
set "INST_ERR=!errorlevel!"

REM Fallback: try with admin-style if per-user failed
if not "!INST_ERR!"=="0" (
    echo  [!] Per-user install failed ^(code=!INST_ERR!^). Trying all-users...
    "!PY_INSTALLER!" /quiet InstallAllUsers=1 PrependPath=1 Include_test=0 Include_launcher=1 Include_pip=1 SimpleInstall=1
    set "INST_ERR=!errorlevel!"
)

del /f /q "!PY_INSTALLER!" >nul 2>&1

if not "!INST_ERR!"=="0" (
    echo  [ERROR] Python install failed code=!INST_ERR!
    echo          1^) Restart PC
    echo          2^) Run setup.bat as Administrator
    echo          3^) Or install manually: https://www.python.org/downloads/
    echo.
    pause
    exit /b 1
)

echo  [OK] Python !PY_VER! install finished.
call :REFRESH_PATH
REM Give Windows a moment to settle PATH / App Paths
timeout /t 2 /nobreak >nul 2>&1

:FIND_AFTER_INSTALL
set "PY="
set "PY_CMD="

if exist "%LocalAppData%\Programs\Python\Python312\python.exe" set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python313\python.exe" set "PY=%LocalAppData%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%LocalAppData%\Programs\Python\Python311\python.exe" set "PY=%LocalAppData%\Programs\Python\Python311\python.exe"
if not defined PY if exist "%ProgramFiles%\Python312\python.exe" set "PY=%ProgramFiles%\Python312\python.exe"
if not defined PY if exist "%ProgramFiles(x86)%\Python312-32\python.exe" set "PY=%ProgramFiles(x86)%\Python312-32\python.exe"
if not defined PY if exist "%ProgramFiles%\Python311\python.exe" set "PY=%ProgramFiles%\Python311\python.exe"

if not defined PY (
    where python >nul 2>&1
    if not errorlevel 1 (
        for /f "delims=" %%i in ('where python 2^>nul') do (
            if not defined PY (
                "%%i" -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" 2>nul
                if not errorlevel 1 set "PY=%%i"
            )
        )
    )
)

if not defined PY (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -c "print(1)" 2>nul
        if not errorlevel 1 (
            set "PY=py"
            set "PY_CMD=py -3.12"
        ) else (
            py -3 -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" 2>nul
            if not errorlevel 1 (
                set "PY=py"
                set "PY_CMD=py -3"
            )
        )
    )
)

if not defined PY (
    echo  [ERROR] Python still not found after install.
    echo          Please RESTART the PC, then run setup.bat again.
    echo          ^(PATH update sometimes needs a reboot.^)
    echo.
    pause
    exit /b 1
)

if not defined PY_CMD set "PY_CMD=!PY!"
echo  [OK] Python ready:
!PY_CMD! --version
echo.

:HAVE_PYTHON
if not defined PY_CMD set "PY_CMD=!PY!"

REM ============================================================
REM Virtual environment
REM ============================================================
if not exist "venv\Scripts\python.exe" (
    echo  [..] Creating virtual environment...
    !PY_CMD! -m venv venv
    if errorlevel 1 (
        echo  [!] venv failed - ensurepip repair try...
        !PY_CMD! -m ensurepip --upgrade >nul 2>&1
        !PY_CMD! -m venv venv --clear
        if errorlevel 1 (
            echo  [ERROR] venv creation failed.
            echo          Restart PC and run setup.bat again.
            pause
            exit /b 1
        )
    )
    echo  [OK] venv created.
) else (
    echo  [OK] venv already exists.
)

set "VENV_PY=%~dp0venv\Scripts\python.exe"
set "VENV_PIP=%~dp0venv\Scripts\pip.exe"

if not exist "!VENV_PY!" (
    echo  [ERROR] venv\Scripts\python.exe missing.
    pause
    exit /b 1
)

REM ============================================================
REM Dependencies
REM ============================================================
echo.
echo  [..] Installing packages ^(first time 2-6 min - internet ON^)...
echo.

"!VENV_PY!" -m pip install --upgrade pip setuptools wheel --quiet
"!VENV_PIP!" install --prefer-binary -r requirements.txt
set "PIP_ERR=!errorlevel!"
if not "!PIP_ERR!"=="0" (
    echo.
    echo  [WARNING] Full requirements failed. Installing core packages...
    "!VENV_PIP!" install --prefer-binary python-dotenv groq ollama google-genai PyAudio sounddevice soundfile pygame edge-tts pyttsx3 SpeechRecognition psutil pywin32 PySide6 requests selenium numpy beautifulsoup4 qrcode pillow
    if errorlevel 1 (
        echo  [WARNING] Some packages missing - limited features.
    ) else (
        echo  [OK] Core packages installed.
    )
) else (
    echo  [OK] All packages installed.
)

REM Extra remote-control deps (safe if already present)
"!VENV_PIP!" install --prefer-binary qrcode pillow --quiet >nul 2>&1

if not exist "logs" mkdir logs
if not exist "data" mkdir data

REM ============================================================
REM .env bootstrap
REM ============================================================
if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo  [OK] .env created from example.
    ) else (
        (
            echo ASSISTANT_NAME=
            echo GROQ_API_KEY=
            echo GEMINI_API_KEY=
            echo TAVILY_API_KEY=
            echo TELEGRAM_BOT_TOKEN=
            echo TELEGRAM_CHAT_ID=
            echo UNLOCK_PIN=
            echo JARVIS_UNLOCK_PIN=
        ) > ".env"
        echo  [OK] .env created.
    )
) else (
    echo  [OK] .env exists.
)

REM ============================================================
REM Configuration wizard
REM ============================================================
echo.
echo  ========================================================
echo    CONFIGURATION
echo    Required : Assistant name + Groq API key
echo    Optional : Gemini, Tavily, Telegram, PIN
echo  ========================================================
echo.
"!VENV_PY!" setup_config.py
if errorlevel 1 (
    echo  [ERROR] Configuration cancelled or failed.
    pause
    exit /b 1
)

set "INPUT_NAME=PC Assistant"
for /f "usebackq tokens=1,* delims==" %%A in (`findstr /B /I "ASSISTANT_NAME=" ".env" 2^>nul`) do (
    set "INPUT_NAME=%%B"
)
if "!INPUT_NAME!"=="" set "INPUT_NAME=PC Assistant"

REM ============================================================
REM Windows Startup - single registry entry
REM ============================================================
call :INSTALL_STARTUP
echo  [OK] Windows Startup registered ^(single entry^).

REM ============================================================
REM Start
REM ============================================================
echo.
echo  ========================================================
echo    Starting !INPUT_NAME! ...
echo    Unlock / wake : say "!INPUT_NAME!"
echo    Dashboard     : Ctrl+A
echo    Phone remote  : dashboard e QR, ba "open remote"
echo    Stop          : Ctrl+C
echo  ========================================================
echo.

"!VENV_PY!" main.py
set "EXITCODE=!ERRORLEVEL!"

echo.
if not "!EXITCODE!"=="0" (
    echo  [ERROR] Exited with code !EXITCODE!
    echo          Check logs folder.
) else (
    echo  Assistant stopped.
)
echo.
pause
endlocal
exit /b 0

REM ============================================================
REM SUBROUTINES
REM ============================================================
:REFRESH_PATH
set "PATH=%LocalAppData%\Programs\Python\Python312;%LocalAppData%\Programs\Python\Python312\Scripts;%LocalAppData%\Programs\Python\Python313;%LocalAppData%\Programs\Python\Python313\Scripts;%LocalAppData%\Programs\Python\Python311;%LocalAppData%\Programs\Python\Python311\Scripts;%ProgramFiles%\Python312;%ProgramFiles%\Python312\Scripts;%ProgramFiles(x86)%\Python312-32;%ProgramFiles(x86)%\Python312-32\Scripts;%PATH%"
for /f "tokens=2*" %%A in ('reg query "HKCU\Environment" /v Path 2^>nul') do set "USER_PATH=%%B"
for /f "tokens=2*" %%A in ('reg query "HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment" /v Path 2^>nul') do set "SYS_PATH=%%B"
if defined USER_PATH set "PATH=!USER_PATH!;!PATH!"
if defined SYS_PATH set "PATH=!SYS_PATH!;!PATH!"
goto :eof

:INSTALL_STARTUP
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "APP_DIR=%~dp0"
set "APP_DIR=!APP_DIR:~0,-1!"

REM Clean old launchers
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
