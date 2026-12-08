@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
py -3.13 -c "import sys; assert sys.version_info[:2] == (3,13)" >nul 2>nul
if not errorlevel 1 (
  py -3.13 -m techrotic_training_triumvirate.worldlab serve --open %*
  goto finished
)
py -3.12 -c "import sys; assert sys.version_info[:2] == (3,12)" >nul 2>nul
if not errorlevel 1 (
  py -3.12 -m techrotic_training_triumvirate.worldlab serve --open %*
  goto finished
)
python -c "import sys; assert sys.version_info[:2] in ((3,12),(3,13))" >nul 2>nul
if not errorlevel 1 (
  python -m techrotic_training_triumvirate.worldlab serve --open %*
  goto finished
)
echo Install Python 3.12 or 3.13, then run this launcher again.
echo The world laboratory requires no third-party Python packages.
:finished
if errorlevel 1 echo The observatory stopped with an error. Review the message above.
pause
endlocal
