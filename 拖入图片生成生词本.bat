@echo off
chcp 65001 >nul
cd /d "%~dp0"

if "%~1"=="" (
    echo 请直接把一张或多张试卷/文章照片拖放到本脚本图标上！
    echo.
    pause
    exit /b 1
)

uv run vocab-extract %*
echo.
pause
