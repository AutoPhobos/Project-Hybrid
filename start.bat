@echo off
rem Double-click to start Project Hybrid. The first time, it also installs everything.
setlocal
cd /d "%~dp0"
title Project Hybrid

if exist ".venv\Scripts\python.exe" goto install

call :find_python
if defined PYTHON goto create

echo Python 3.12 or newer was not found.
choice /c YN /m "Install Python 3.13 now with winget"
if errorlevel 2 goto no_python
winget install -e --id Python.Python.3.13
call :find_python
if not defined PYTHON goto no_python

:create
echo Setting up, this takes a minute...
%PYTHON% -m venv .venv
if errorlevel 1 goto failed

:install
rem Install again only when pyproject.toml has changed since the last time.
fc /b pyproject.toml ".venv\installed.toml" >nul 2>&1
if not errorlevel 1 goto run
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -e .
if errorlevel 1 goto failed
copy /y pyproject.toml ".venv\installed.toml" >nul

:run
".venv\Scripts\python.exe" -m project_hybrid %*
if errorlevel 1 goto failed
exit /b 0

:no_python
echo.
echo Please install Python 3.13 from https://www.python.org/downloads/windows/
echo and then start this file again.
pause
exit /b 1

:failed
echo.
echo Something went wrong. The text above says what.
pause
exit /b 1

rem Sets PYTHON to the first Python that is new enough.
:find_python
set "PYTHON="
call :try py -3
call :try python
call :try "%LOCALAPPDATA%\Programs\Python\Python314\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
call :try "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
call :try "%ProgramFiles%\Python313\python.exe"
exit /b 0

:try
if defined PYTHON exit /b 0
%* -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>&1
if not errorlevel 1 set PYTHON=%*
exit /b 0
