@echo off
chcp 65001 >nul
setlocal
set "KIT_DIR=D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1\"
rem v11.42: repair canonical alias BEFORE the guard, then one supervisor pass.
python -I -B "%KIT_DIR%app\scripts\core_supervisor.py" --alias-only > "%TEMP%\khattri-core-alias.log" 2>&1
if not exist "%KIT_DIR%VERSION.json" exit /b 2
if exist "%KIT_DIR%VERSION.json" (
  if not exist "%KIT_DIR%runtime" mkdir "%KIT_DIR%runtime"
  python -I -B "%KIT_DIR%app\scripts\core_supervisor.py" --once > "%KIT_DIR%runtime\core-supervisor-pass.log" 2>&1
)
set "APP_DIR=%KIT_DIR%app"
set "RUNTIME_DIR=%KIT_DIR%runtime"
rem KHATTRI v11.18 keep-alive: relaunches 1-START only when the worker is
rem absent. Runs from Task Scheduler every 5 minutes. It NEVER kills, stops
rem or touches any process, file or task - it only starts 1-START (minimized)
rem when every guard below agrees the loop is down. One log line is appended
rem per relaunch only (not per check), so the log stays tiny.
rem 1. Owner halted or paused the loop -> never launch through it.
if exist "%APP_DIR%\STOP" goto :EOF
if exist "%APP_DIR%\PAUSE.flag" goto :EOF
rem 2. Genuine security halt -> a human must inspect first; never launch.
if exist "%RUNTIME_DIR%\SECURITY-HALT.flag" goto :EOF
rem 3. Frozen heartbeat check: a stale heartbeat means the worker is
rem    alive but stuck. KeepAlive may relaunch even if :8090 answers.
set "STALE_HB=0"
if exist "%RUNTIME_DIR%\heartbeat.json" python -I -B "%KIT_DIR%heartbeat_watchdog.py" --path "%RUNTIME_DIR%\heartbeat.json" --max-age 300 >nul 2>&1
if errorlevel 1 set "STALE_HB=1"
rem 4. Worker alive (dashboard :8090 LISTENING) and heartbeat fresh -> nothing to do.
netstat -ano | findstr /R /C:":8090 .*LISTENING" >nul 2>&1
if not errorlevel 1 if "%STALE_HB%"=="0" goto :EOF
rem 5. Worker absent or heartbeat stale -> relaunch minimized. 1-START's own double-launch
rem guard dedupes the tiny race if two keep-alive fires ever overlap.
if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"
rem 6. Self-heal legacy LF-only lines in 1-START before relaunch (cmd.exe parse bug).
python -I -B -c "p=r'%KIT_DIR%1-START-LIVE-24X7-CORE-V11.cmd'; b=open(p,'rb').read().replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'); open(p,'wb').write(b)" >nul 2>&1
>> "%RUNTIME_DIR%\keepalive.log" echo [%DATE% %TIME%] relaunching 1-START reason=worker_absent_or_heartbeat_stale stale_hb=%STALE_HB%
start "KHATTRI-1-START" /min "%KIT_DIR%1-START-LIVE-24X7-CORE-V11.cmd"
:EOF
