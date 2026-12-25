@echo off
rem Trades the account you chose on the desk's Active page, through the TradingView window on this PC.
rem It presses nothing while the switch on that page is Off. Close this window to stop it.
title Account trader
cd /d "%~dp0"
:again
".venv-speech\Scripts\python.exe" -X utf8 -m desktop.trader %*
if %errorlevel% equ 3 goto end
echo.
echo It stopped. It starts again in 10 seconds. Close this window if you do not want that.
timeout /t 10 /nobreak >nul
goto again
:end
pause
