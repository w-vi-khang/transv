@echo off
title TransV
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
pause
