@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
  goto check
)
set "PY=python"
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1 && goto check
set "PY=py -3"
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1 && goto check
echo Please install Python 3.11 or newer.
goto fail
:check
%PY% -c "import starlette,uvicorn,httpx,pydantic; assert pydantic.VERSION.startswith('2.')" >nul 2>&1 && goto run
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv || goto fail
)
set "PY=.venv\Scripts\python.exe"
%PY% -m pip install -r requirements.txt || goto fail
:run
%PY% -m app.server
if errorlevel 1 goto fail
exit /b 0
:fail
pause
exit /b 1
