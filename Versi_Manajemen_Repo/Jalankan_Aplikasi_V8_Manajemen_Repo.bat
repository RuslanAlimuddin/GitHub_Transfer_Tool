@echo off
cd /d "%~dp0"
py -3 GitHub_Transfer_Tool_V8_Manajemen_Repo.py
if errorlevel 1 pause
