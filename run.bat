@echo off
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv
.venv\Scripts\python -m pip install -q customtkinter pyserial
.venv\Scripts\python rigid3d_studio.py
if errorlevel 1 pause
