@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "AS_ROOT=%~dp0"
rem sin barra final: evita que \" se interprete como comilla escapada al pasar el argumento a PowerShell
if "%AS_ROOT:~-1%"=="\" set "AS_ROOT=%AS_ROOT:~0,-1%"
set "AS_PY=%AS_ROOT%\runtime\python.exe"

if not exist "%AS_PY%" (
  echo Preparando AutoServer AI por primera vez... / Preparing AutoServer AI for the first time...
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%AS_ROOT%\scripts\Bootstrap.ps1" -Root "%AS_ROOT%"
  if errorlevel 1 (
    echo.
    echo No se pudo preparar AutoServer AI. Comprueba la conexion a Internet.
    echo Could not prepare AutoServer AI. Check your Internet connection.
    pause
    exit /b 1
  )
)

rem Acceso directo en el escritorio (se crea una sola vez)
if not exist "%AS_ROOT%\state\shortcut.done" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%AS_ROOT%\scripts\Desktop.ps1" -Action Create -Root "%AS_ROOT%" >nul 2>&1
  if not exist "%AS_ROOT%\state" mkdir "%AS_ROOT%\state"
  echo ok> "%AS_ROOT%\state\shortcut.done"
)

if /i "%~1"=="--web" goto web
if /i "%~1"=="--no-wpf" goto web

rem Panel nativo de Windows (WPF); incluye boton para abrir el panel web completo
net session >nul 2>&1
if errorlevel 1 (
  rem sin privilegios: el panel WPF no necesita administrador
) 
powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -File "%AS_ROOT%\scripts\Show-Dashboard.ps1" -Root "%AS_ROOT%"
if errorlevel 1 goto web
exit /b 0

:web
"%AS_PY%" -B "%AS_ROOT%\app\cli.py" open-panel
if errorlevel 1 (
  echo.
  echo No se pudo abrir el panel. Revisa logs\panel.log
  pause
)
exit /b %errorlevel%
