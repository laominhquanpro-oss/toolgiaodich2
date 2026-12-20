@echo off
chcp 65001 >nul
cd /d %~dp0
python -c "import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)"
if errorlevel 1 (
  echo Can Python 3.9 tro len. Tai ban moi tai https://www.python.org/downloads/
  pause
  exit /b 1
)
python main.py --check
pause
