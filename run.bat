@echo off
rem =============================================================================
rem  Commodity News Daily Pipeline - Windows Launcher (ASCII + CRLF safe)
rem  Auto-detects a Python interpreter with required dependencies and locks UTF-8.
rem =============================================================================

setlocal enabledelayedexpansion
chcp 65001 >nul 2>nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "SCRIPT_DIR=%~dp0"
cd /d "%SCRIPT_DIR%"

set "PYFOUND="

for %%P in (
    "%PYTHON_BIN%"
    "python"
    "python3"
    "%USERPROFILE%\miniconda3\python.exe"
    "%USERPROFILE%\anaconda3\python.exe"
    "%USERPROFILE%\miniforge3\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
    "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
    "C:\ProgramData\miniconda3\python.exe"
    "C:\ProgramData\Anaconda3\python.exe"
    "C:\Python313\python.exe"
    "C:\Python312\python.exe"
) do (
    if "!PYFOUND!"=="" call :probe "%%~P"
)

echo ==============================================================
echo  Probing Python interpreter (requires: playwright bs4 feedparser pypdf)
echo ==============================================================

if "!PYFOUND!"=="" (
    echo.
    echo [ERROR] No Python interpreter found with all required dependencies.
    echo   python -m pip install -r "%SCRIPT_DIR%requirements.txt"
    echo   python -m playwright install chromium
    endlocal
    exit /b 1
)

echo  Locked Python: !PYFOUND!
for /f "tokens=*" %%v in ('"!PYFOUND!" --version 2^>^&1') do echo  Version: %%v
echo ==============================================================
echo.

rem ---- Strict argument allowlist (prevents CWE-78 command injection) ----
set "SAFE_ARGS="
:parse_args
if "%~1"=="" goto :args_ok
set "ARG=%~1"
echo "!ARG!"|findstr /r "[&|<>^%%;]" >nul
if not errorlevel 1 (
    echo [ERROR] Illegal shell metacharacter rejected: !ARG!
    endlocal
    exit /b 2
)
if /i "!ARG!"=="--date" (
    shift
    if "%~1"=="" (
        echo [ERROR] --date requires a value
        endlocal
        exit /b 2
    )
    set "DATEVAL=%~1"
    echo "!DATEVAL!"|findstr /r "[&|<>^%%; ]" >nul
    if not errorlevel 1 (
        echo [ERROR] --date contains illegal characters: !DATEVAL!
        endlocal
        exit /b 2
    )
    echo(!DATEVAL!|findstr /r "^[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]$" >nul
    if errorlevel 1 (
        echo [ERROR] --date format must be YYYY-MM-DD
        endlocal
        exit /b 2
    )
    set "SAFE_ARGS=!SAFE_ARGS! --date "!DATEVAL!""
    shift
    goto :parse_args
)
if /i "!ARG!"=="--ignore-history" (
    set "SAFE_ARGS=!SAFE_ARGS! --ignore-history"
    shift
    goto :parse_args
)
if /i "!ARG!"=="--help" (
    set "SAFE_ARGS=!SAFE_ARGS! --help"
    shift
    goto :parse_args
)
if /i "!ARG!"=="-h" (
    set "SAFE_ARGS=!SAFE_ARGS! -h"
    shift
    goto :parse_args
)
echo [ERROR] Unsupported argument: !ARG!
endlocal
exit /b 2

:args_ok
"!PYFOUND!" "%SCRIPT_DIR%run_daily_pipeline.py" !SAFE_ARGS!

endlocal
exit /b %ERRORLEVEL%

:probe
set "PY=%~1"
if "!PY!"=="" exit /b 1

where "!PY!" >nul 2>nul
if errorlevel 1 (
    if not exist "!PY!" exit /b 1
)

"!PY!" -c "import playwright,bs4,feedparser,pypdf" >nul 2>&1
if errorlevel 1 exit /b 1

set "PYFOUND=!PY!"
exit /b 0
