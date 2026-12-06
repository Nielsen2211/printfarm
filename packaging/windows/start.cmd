@echo off
rem Starts PrintFarm. The scheduled task "PrintFarm" runs this when Windows starts (as SYSTEM, in the background).
set PRINTFARM_INSTALL=windows
set PYTHONUNBUFFERED=1
set PYTHONUTF8=1
set DATA=%ProgramData%\PrintFarm
if not exist "%DATA%" mkdir "%DATA%"
rem keep the log small: start a new one past 10 MB
for %%F in ("%DATA%\printfarm.log") do if %%~zF GTR 10000000 move /y "%DATA%\printfarm.log" "%DATA%\printfarm.old.log" >nul
cd /d "%~dp0printfarm"
"%~dp0python\python.exe" run.py --data "%DATA%" --port 80 --fallback-port 8080 >> "%DATA%\printfarm.log" 2>&1
