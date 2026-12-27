@echo off
rem Double-click to see what the agent did. Close this window to stop.
title OKX Agent AI
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dashboard.ps1"
if errorlevel 1 pause
