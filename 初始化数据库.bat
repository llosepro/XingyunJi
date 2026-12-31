@echo off
chcp 65001 >nul
title 星云纪数据库初始化
cd /d "%~dp0" || exit /b 1
echo.
echo   ============================================
echo    星云纪 - MySQL 数据库初始化
echo    稍后请在提示处输入 MySQL root 密码（不显示）
echo   ============================================
echo.
where pwsh >nul 2>nul
if %errorlevel%==0 (
  pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0db_init.ps1"
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0db_init.ps1"
)
