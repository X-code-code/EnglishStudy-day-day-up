@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
    echo 请直接把一张或多张试卷照片拖放到本脚本图标上！
    echo.
    pause
    exit /b 1
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m vocab_extractor.cli %*
) else (
    uv run vocab-extract %*
)
echo.
pause
