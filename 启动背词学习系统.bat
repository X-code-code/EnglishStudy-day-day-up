@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动专升本背词学习系统...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m vocab_extractor.server
) else (
    uv run vocab-app
)
pause
