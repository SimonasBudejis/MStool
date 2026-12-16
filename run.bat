@echo off
rem Windows. First run installs everything into .venv.
cd /d "%~dp0"
rem Some PCs end up with the code folder as "MStool"; Python would not find it then.
set PYTHONCASEOK=1
if exist .venv\.ready goto run
py -3 -m venv .venv || goto fail
.venv\Scripts\python -m pip install -q -r requirements.txt || goto fail
.venv\Scripts\python -m playwright install chromium || goto fail
type nul > .venv\.ready
:run
rem One line, so an update that rewrites this file cannot confuse the running copy.
.venv\Scripts\python -m mstool %* & exit /b
:fail
echo Setup failed. Is Python 3.10 or newer installed?
pause
