@echo off
rem Starts Spoolmill. The scheduled task "Spoolmill" runs this when Windows starts (as SYSTEM, in the background).
set SPOOLMILL_INSTALL=windows
set PYTHONUNBUFFERED=1
set PYTHONUTF8=1
set DATA=%ProgramData%\Spoolmill
if not exist "%DATA%" mkdir "%DATA%"
rem keep the log small: start a new one past 10 MB
for %%F in ("%DATA%\spoolmill.log") do if %%~zF GTR 10000000 move /y "%DATA%\spoolmill.log" "%DATA%\spoolmill.old.log" >nul
cd /d "%~dp0printfarm"
"%~dp0python\python.exe" run.py --data "%DATA%" --port 80 --fallback-port 8080 >> "%DATA%\spoolmill.log" 2>&1
