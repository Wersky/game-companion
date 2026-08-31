@echo off
cd /d "%~dp0"
set PYTHON=D:\Conda\python.exe

if not exist "%PYTHON%" (
    echo [ERROR] Python not found: %PYTHON%
    pause
    exit /b 1
)

echo [Game Companion] Starting...
"%PYTHON%" main.py
pause
