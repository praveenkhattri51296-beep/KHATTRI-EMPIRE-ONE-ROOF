@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================================
echo   KHATTRI SAFE CLEANUP - DRY RUN. NOTHING IS MOVED OR DELETED HERE.
echo   Edit WORKSHOP below to point at your workshop/arena temp folder.
echo ============================================================================
set "WORKSHOP=%~dp0..\workshop"
python -I -B safe_cleanup.py --root "%WORKSHOP%" --min-age-days 30
echo.
echo To archive for real (still reversible, manifest written):
echo    python safe_cleanup.py --root "%WORKSHOP%" --min-age-days 30 --apply
pause
