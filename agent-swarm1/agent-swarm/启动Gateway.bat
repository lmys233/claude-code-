@echo off
cd /d "%~dp0"
echo ========================================
echo   Gateway 启动中...
echo ========================================
python start_gateway.py
pause
