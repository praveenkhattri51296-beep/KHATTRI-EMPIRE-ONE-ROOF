# SAFETY HOLD: task removal and directory cleanup are disabled in this source.
# Existing installations and historical packages are not modified by this file.
# An owner can pause the scheduled task in Windows Task Scheduler separately;
# a pause does not prove that a currently running instance has stopped.
Write-Error 'Owner Guardian removal is on safety hold. No task or files were changed.'
exit 1
