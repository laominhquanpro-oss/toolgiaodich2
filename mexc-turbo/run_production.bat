@echo off
chcp 65001 >nul
cd /d %~dp0
set /a TRIES=0
:loop
set /a TRIES+=1
echo [%date% %time%] Khoi dong MEXC TURBO (lan %TRIES%)...
python main.py %*
echo [%date% %time%] Tool da dung (ma loi %ERRORLEVEL%).
if %TRIES% GEQ 10 (
  echo Da thu lai 10 lan - dung han. Kiem tra logs\tool.log va SU-CO.md.
  pause
  exit /b 1
)
echo Tu khoi dong lai sau 15 giay... (dong cua so nay de dung han)
timeout /t 15 /nobreak >nul
goto loop
