@echo off
chcp 65001 >nul
setlocal
set "KIT_DIR=D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11\"
if not exist "%KIT_DIR%VERSION.json" exit /b 2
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
rem 3. Worker alive (dashboard :8090 LISTENING) -> nothing to do.
netstat -ano | findstr /R /C:":8090 .*LISTENING" >nul 2>&1
if not errorlevel 1 goto :EOF
rem 4. Worker absent -> relaunch minimized. 1-START's own double-launch
rem guard dedupes the tiny race if two keep-alive fires ever overlap.
if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"
>> "%RUNTIME_DIR%\keepalive.log" echo [%DATE% %TIME%] worker absent (:8090 silent), relaunching 1-START
start "KHATTRI-1-START" /min "%KIT_DIR%1-START-LIVE-24X7-CORE-V11.cmd"
:EOF
