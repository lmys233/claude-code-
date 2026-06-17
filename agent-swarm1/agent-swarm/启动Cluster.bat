@echo off
cd /d "%~dp0"
set "PATH=%APPDATA%\npm;%PATH%"
echo ========================================
echo   Cluster 启动中...
echo ========================================
python start_cluster.py
pause
