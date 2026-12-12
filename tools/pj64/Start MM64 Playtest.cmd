@echo off
rem Minigame Master 64 playtest: double-click to play the newest test ROM with full capture.
rem Drag a ROM onto this file to play that one instead.
title MM64 Playtest
if "%~1"=="" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mm64_playtest.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mm64_playtest.ps1" -Rom "%~1"
)
