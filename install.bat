@echo off
setlocal EnableDelayedExpansion
if exist "%~dp0install.ps1" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
    set "EC=!ERRORLEVEL!"
) else (
    set "JPC_PS1=%~dp0install.ps1"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}; $u = if ($env:JPC_INSTALL_PS1_URL) { $env:JPC_INSTALL_PS1_URL } else { 'https://raw.githubusercontent.com/KozlovEvgeny/just-photo-copier/main/install.ps1' }; Invoke-WebRequest -Uri $u -OutFile $env:JPC_PS1 -UseBasicParsing -TimeoutSec 30"
    set "EC=!ERRORLEVEL!"
    if "!EC!"=="0" if exist "%~dp0install.ps1" (
        call "%~f0" %*
        exit /b !ERRORLEVEL!
    )
)
if not "!EC!"=="0" (
    echo.
    echo Installer exited with error code !EC!.
    pause
)
exit /b !EC!
