@echo off
rem ACXi launcher. SPDX-License-Identifier: MPL-2.0
rem Extra arguments are passed to the game, for example --fullscreen
rem Messages use labels, not ( ) blocks: a folder name such as "ACXi (1)"
rem would end a block early when the path is expanded inside it.
setlocal
set "PLAYER=%~dp0source\local\player"
if not exist "%PLAYER%\ACXiNative.exe" goto not_installed
if not exist "%PLAYER%\game\ACE-Xi.app\" goto missing_game
rem The game path is given explicitly: ACXiNative.exe only finds it by itself
rem when started with no arguments at all.
start "" /D "%PLAYER%" "%PLAYER%\ACXiNative.exe" "%PLAYER%\game\ACE-Xi.app" %*
exit /b 0

:not_installed
echo ACXi is not installed yet. Double-click Setup-ACXi.bat first.
goto fail

:missing_game
echo The game files are missing from:
echo   %PLAYER%\game
echo Run Setup-ACXi.bat again to restore them.

:fail
echo.
pause
exit /b 1
