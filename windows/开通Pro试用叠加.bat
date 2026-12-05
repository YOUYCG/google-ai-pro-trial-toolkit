@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Pro trial stacking

set "PY="
for %%P in (py.exe) do if not defined PY if exist "%%~$PATH:P" set "PY=py -3"
if not defined PY for %%P in (python.exe) do if not defined PY if exist "%%~$PATH:P" set "PY=python"
if not defined PY (
  echo [X] Python not found. Install Python 3.9+ first.
  pause & exit /b 1
)

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo ============================================================
echo   Google AI Pro free trial stacking
echo ============================================================
echo.
echo   TODAY CHARGE: US$0.00
echo   You must tap [Subscribe] TWICE by hand.
echo   Do NOT disconnect the network during "processing".
echo ============================================================
echo.

%PY% "pro_trials.py"

echo.
pause