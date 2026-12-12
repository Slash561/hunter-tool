@echo off
rem Double-click to start Hunter Tool (from source).
cd /d "%~dp0"
hatch run app
if errorlevel 1 pause
