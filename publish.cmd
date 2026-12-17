@echo off
rem Uploads your latest changes to https://kavayost.github.io/steam-price-checker/
rem Double-click this file after you change the app.
cd /d "%~dp0"
git add -A
git diff --cached --quiet && (echo Nothing changed since the last upload. & pause & exit /b)
set /p MSG=What did you change?
if "%MSG%"=="" set MSG=Update
git commit -m "%MSG%"
git push
echo.
echo Done. The website updates in about a minute.
pause
