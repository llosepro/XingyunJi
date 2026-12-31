@echo off
setlocal
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "ROOT=%~dp0"
if not exist "%ROOT%launcher.py" if defined XINGYUN_HOME set "ROOT=%XINGYUN_HOME%\"
if not exist "%ROOT%launcher.py" goto missing
if not exist "%ROOT%.venv\Scripts\python.exe" goto missing
cd /d "%ROOT%" || goto missing
".venv\Scripts\python.exe" -u launcher.py start
set "RESULT=%ERRORLEVEL%"
goto finish
:missing
echo [星云纪] 请检查项目目录及 Python 环境，可将脚本放入项目根目录或设置 XINGYUN_HOME。
set "RESULT=1"
:finish
if not defined HASAHEI_NO_PAUSE pause
exit /b %RESULT%
