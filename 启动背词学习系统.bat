@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动专升本背词 & 提词学习系统...
uv run vocab-app
pause
