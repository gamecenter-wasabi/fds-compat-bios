@echo off
setlocal
if "%~1"=="" (
    set "OUT=%~dp0out\disksys.rom"
) else (
    set "OUT=%~f1"
)
python -B -s "%~dp0build.py" --output "%OUT%"
exit /b %errorlevel%
