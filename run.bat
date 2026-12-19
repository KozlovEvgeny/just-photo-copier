@echo off
setlocal
set "ROOT_DIR=%~dp0"
set "PYTHONPATH=%ROOT_DIR%src;%PYTHONPATH%"

if exist "%ROOT_DIR%.venv\Scripts\pythonw.exe" (
    start "" /B "%ROOT_DIR%.venv\Scripts\pythonw.exe" -m just_photo_copier.main %*
    exit /b 0
)
if exist "%ROOT_DIR%.venv\Scripts\python.exe" (
    "%ROOT_DIR%.venv\Scripts\python.exe" -m just_photo_copier.main %*
    exit /b %ERRORLEVEL%
)

where pythonw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" /B pythonw -m just_photo_copier.main %*
    exit /b 0
)

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -m just_photo_copier.main %*
    exit /b %ERRORLEVEL%
)

python -m just_photo_copier.main %*
exit /b %ERRORLEVEL%
