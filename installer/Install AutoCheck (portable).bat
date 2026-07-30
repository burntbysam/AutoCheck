@echo off
REM ===================================================================
REM  AutoCheck - portable install (recommended).
REM
REM  Use this when you have AutoCheck.exe. It needs NOTHING else:
REM  no Python, no internet, no Administrator.
REM
REM  Double-click this file.
REM ===================================================================
setlocal

echo.
echo  Installing AutoCheck. This only takes a few seconds.
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-exe.ps1" %*
set RC=%ERRORLEVEL%

echo.
if %RC% NEQ 0 (
    echo  ------------------------------------------------------------
    echo   INSTALL FAILED. The message above says why.
    echo  ------------------------------------------------------------
) else (
    echo  Finished. Look for the AutoCheck icon on your Desktop.
)
echo.
pause
endlocal
exit /b %RC%
