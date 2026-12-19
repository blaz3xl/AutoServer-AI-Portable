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

rem Unica interfaz (igual en Windows, Linux y macOS): arranca el panel y abre el navegador.
rem Cerrar la pestana no apaga el servidor; para apagarlo todo hay un boton en el panel.
"%AS_PY%" -B "%AS_ROOT%\app\cli.py" open-panel
if errorlevel 1 (
  echo.
  echo No se pudo abrir el panel. Revisa logs\panel.log
  pause
)
exit /b %errorlevel%
