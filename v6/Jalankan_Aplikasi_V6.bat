@echo off
cd /d "%~dp0"
py -3 GitHub_Transfer_Tool_V6.py
if errorlevel 1 pause
