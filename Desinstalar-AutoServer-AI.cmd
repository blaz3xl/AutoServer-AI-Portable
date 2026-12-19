@echo off
setlocal
cd /d "%~dp0"
set "AS_ROOT=%~dp0"
rem sin barra final: evita que \" se interprete como comilla escapada al pasar el argumento a PowerShell
if "%AS_ROOT:~-1%"=="\" set "AS_ROOT=%AS_ROOT:~0,-1%"
echo.
echo  AutoServer AI - Desinstalar / Uninstall
echo  -----------------------------------------
echo  Se detendra el servidor, se quitara el acceso directo del escritorio,
echo  la regla de firewall (si existe) y se borrara TODA esta carpeta.
echo  The server will stop, the desktop shortcut and firewall rule (if any)
echo  will be removed, and this WHOLE folder will be deleted.
echo.
choice /c SN /n /m "Continuar? / Continue? [S=Si/Yes, N=No] "
if errorlevel 2 exit /b 0
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%AS_ROOT%\scripts\Uninstall.ps1" -Root "%AS_ROOT%"
timeout /t 4 /nobreak >nul
exit /b 0
