@echo off
setlocal
title Network Lab Server

if not exist "%~dp0lab_server.py" goto missing_script
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto use_py
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto use_python
python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 goto use_python3
echo ERROR: Python 3.10 or later was not found.
goto failed

:use_py
set "launcher=py -3"
goto launch
:use_python
set "launcher=python"
goto launch
:use_python3
set "launcher=python3"

:launch
if /i "%~1"=="--check" goto check
echo Network Lab: HTTP TCP 8080, UDP echo 8081.
echo Press Ctrl+C to stop the server.
%launcher% "%~dp0lab_server.py" --host 0.0.0.0 --port 8080
set "server_exit=%errorlevel%"
if "%server_exit%"=="0" exit /b 0
echo ERROR: Server exited with code %server_exit%. See the message above.
pause
exit /b %server_exit%

:check
%launcher% "%~dp0lab_server.py" --help
exit /b %errorlevel%

:missing_script
echo ERROR: lab_server.py must be beside this BAT file.
:failed
if /i not "%~1"=="--check" pause
exit /b 1
