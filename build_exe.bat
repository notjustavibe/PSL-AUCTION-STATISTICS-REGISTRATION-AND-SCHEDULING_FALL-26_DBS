@echo off
REM Run this on WINDOWS (an .exe built on Linux/Mac will not run on Windows).
python -m pip install --upgrade pyinstaller
pyinstaller --noconfirm --clean psl.spec
echo.
echo Done. Your program is  dist\PSL2027.exe
echo Copy that single file anywhere; on first run it creates psl.db, gui_settings.json and an exports folder next to itself.
pause
