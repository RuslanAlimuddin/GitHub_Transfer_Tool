@echo off
cd /d "%~dp0"
py -3 GitHub_Transfer_Tool_V7_Multi_Pilih.py
if errorlevel 1 pause
