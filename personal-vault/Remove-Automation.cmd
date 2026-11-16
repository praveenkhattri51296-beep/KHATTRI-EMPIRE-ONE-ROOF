@echo off
setlocal EnableExtensions DisableDelayedExpansion
echo Removal is on safety hold; no task, setting, or file was changed.
echo If an old task exists, pause it through Windows Task Scheduler instead.
echo Existing encrypted backups and settings should be preserved for review.
pause
exit /b 2
