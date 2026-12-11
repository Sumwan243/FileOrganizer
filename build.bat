@echo off
python -m pip install --upgrade pyinstaller
pyinstaller --noconfirm --onefile --windowed --icon icon.ico --name FileOrganizer gui.py
echo.
echo Done: dist\FileOrganizer.exe
pause
