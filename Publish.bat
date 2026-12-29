@echo off
rem Team Test Tracker - Publish (admins only). Double-click to update the team page.
cd /d "%~dp0publish"
python publish.py %*
echo.
pause
