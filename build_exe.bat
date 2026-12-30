@echo off
cd /d "%~dp0"
if not exist .venv py -3 -m venv .venv
.venv\Scripts\python -m pip install -q customtkinter pyserial pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name Rigid3DStudio --collect-all customtkinter rigid3d_studio.py
echo Cikti: dist\Rigid3DStudio\Rigid3DStudio.exe
pause
