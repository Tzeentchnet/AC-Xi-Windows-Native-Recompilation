@echo off
rem ACXi Windows setup launcher. SPDX-License-Identifier: MPL-2.0
rem Builds ACXi from the player's own IPA with the tools in this package.
rem Optional: drag an IPA onto this file, or pass its path as the first argument.
setlocal
where powershell.exe >nul 2>&1
if errorlevel 1 (
  echo Windows PowerShell was not found. It is part of Windows 10 and 11;
  echo make sure it has not been removed or blocked.
  echo.
  pause
  exit /b 1
)
if "%~1"=="" (
  powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
) else (
  powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -IpaPath "%~f1"
)
set "RESULT=%ERRORLEVEL%"
echo.
pause
exit /b %RESULT%
