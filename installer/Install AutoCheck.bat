@echo off
REM ===================================================================
REM  AutoCheck - one-click installer for Windows.
REM  Double-click this file. It installs everything AutoCheck needs and
REM  puts a shortcut on your Desktop.
REM ===================================================================
setlocal

echo.
echo  Installing AutoCheck. This can take a few minutes the first time.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set RC=%ERRORLEVEL%

echo.
if %RC% NEQ 0 (
    echo  ------------------------------------------------------------
    echo   INSTALL FAILED. The message above says why.
    echo   If it mentions Python, install Python 3.11+ from
    echo   https://www.python.org/downloads/ ^(tick "Add python.exe to
    echo   PATH"^) and run this again.
    echo  ------------------------------------------------------------
) else (
    echo  Finished. Look for the AutoCheck icon on your Desktop.
)
echo.
pause
endlocal
exit /b %RC%
