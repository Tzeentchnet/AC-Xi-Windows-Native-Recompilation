@echo off
rem ACXi launcher. SPDX-License-Identifier: MPL-2.0
rem Extra arguments are passed to the game, for example --fullscreen
setlocal
set "PLAYER=%~dp0source\local\player"
if not exist "%PLAYER%\ACXiNative.exe" (
  echo ACXi is not installed yet. Double-click Setup-ACXi.bat first.
  echo.
  pause
  exit /b 1
)
if not exist "%PLAYER%\game\ACE-Xi.app\" (
  echo The game files are missing from:
  echo   %PLAYER%\game
  echo Run Setup-ACXi.bat again to restore them.
  echo.
  pause
  exit /b 1
)
rem The game path is given explicitly: ACXiNative.exe only finds it by itself
rem when started with no arguments at all.
start "" /D "%PLAYER%" "%PLAYER%\ACXiNative.exe" "%PLAYER%\game\ACE-Xi.app" %*
