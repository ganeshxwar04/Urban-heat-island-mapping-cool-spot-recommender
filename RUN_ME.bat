@echo off
setlocal
cd /d "%~dp0"
title Cool Spot Finder - Project Launcher
echo ==================================================
echo   Cool Spot Finder - Project Launcher
echo ==================================================
echo.
if not exist ".venv\Scripts\python.exe" (
  echo Creating project environment with Python 3.12...
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Python 3.12 was not found by the Python launcher.
    echo Run py -0p in Command Prompt to check installed versions.
    pause
    exit /b 1
  )
)
echo Installing or updating required packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo Starting Cool Spot Finder. Keep this window open while using it.
".venv\Scripts\python.exe" -m streamlit run app.py
if errorlevel 1 goto failed
goto end
:failed
echo.
echo Setup or launch failed. Check the error messages above and confirm internet access.
pause
exit /b 1
:end
pause
