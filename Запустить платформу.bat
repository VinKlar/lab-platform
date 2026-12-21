@echo off
setlocal
chcp 65001 >nul
title Платформа практик
cd /d "%~dp0"

if not exist "hub.py" goto missing

set "launcher="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "launcher=py -3"
if not defined launcher (
    python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 set "launcher=python"
)
if not defined launcher (
    python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 set "launcher=python3"
)
if not defined launcher goto nopython

%launcher% hub.py %*
set "code=%errorlevel%"
if not "%code%"=="0" (
    echo.
    echo Платформа завершилась с кодом %code%. Смотрите сообщение выше.
    pause
)
exit /b %code%

:nopython
echo.
echo Не найден Python 3.10 или новее.
echo Установите Python с https://www.python.org/downloads/
echo При установке отметьте "Add python.exe to PATH".
echo.
pause
exit /b 1

:missing
echo.
echo Файл hub.py должен лежать рядом с этим файлом.
echo.
pause
exit /b 1
