@echo off
chcp 65001 >nul
echo ================================================
echo   Hardware Monitor - Build Script
echo ================================================
echo.

:: Check Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.9+ and add to PATH.
    pause & exit /b 1
)

:: Install/upgrade dependencies
echo [1/3] Installing dependencies...
pip install psutil GPUtil wmi pyinstaller --quiet
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause & exit /b 1
)

:: Build EXE
echo [2/3] Building EXE with PyInstaller...
pyinstaller ^
    --onefile ^
    --windowed ^
    --name "HardwareMonitor" ^
    --add-data "." ^
    --hidden-import psutil ^
    --hidden-import GPUtil ^
    --hidden-import wmi ^
    --hidden-import pythoncom ^
    --hidden-import pywintypes ^
    monitor.py

if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause & exit /b 1
)

:: Copy result
echo [3/3] Done!
echo.
echo Output: dist\HardwareMonitor.exe
echo.
echo ================================================
echo   NOTE: For GPU temperature support, install
echo   OpenHardwareMonitor or LibreHardwareMonitor
echo   and run it as Administrator first.
echo ================================================
echo.
pause
