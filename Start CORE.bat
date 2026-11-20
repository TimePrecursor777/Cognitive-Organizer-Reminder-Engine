@echo off
setlocal
rem Double-click this file to start CORE.
rem It looks for your Python in this order: the CORE_PYTHON setting, the .venv-core folder next to this
rem project (PycharmProjects\.venv-core), a .venv inside the project, then plain "python".
cd /d "%~dp0"
set "PY="
if defined CORE_PYTHON set "PY=%CORE_PYTHON%"
if not defined PY if exist "%~dp0..\.venv-core\Scripts\python.exe" set "PY=%~dp0..\.venv-core\Scripts\python.exe"
if not defined PY if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
if not defined PY set "PY=python"
cd desktop
"%PY%" -c "import googleapiclient, google_auth_oauthlib" 2>nul
if errorlevel 1 goto install
goto run

:install
echo Installing the packages CORE needs. This only happens the first time.
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:run
echo Starting CORE. Close this window to stop it.
"%PY%" -m core panel
if errorlevel 1 goto failed
goto end

:failed
echo.
echo Something went wrong. The message above says what. Python used: %PY%
pause

:end
