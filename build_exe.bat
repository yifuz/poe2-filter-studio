@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=python"
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1 || set "PY=py -3"
%PY% scripts\build_exe.py
if errorlevel 1 (
  echo Build failed. Check the messages above.
  pause
  exit /b 1
)
echo Built dist\PoE2FilterStudio.exe
exit /b 0
