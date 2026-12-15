@echo off
cd /d "%~dp0"
echo.
echo   echo - pushing to github.com/Meto-ce/echo
echo.
git remote remove origin 2>nul
git remote add origin https://github.com/Meto-ce/echo.git
git push -u origin main
echo.
if %errorlevel%==0 (
  echo   done. open https://github.com/Meto-ce/echo
) else (
  echo   push failed. if it asked you to sign in, sign in in the browser and run this again.
)
echo.
pause
