@echo off
title TransV setup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -WithSeparation %*
pause
