# Crea o elimina el acceso directo "AutoServer AI" en el escritorio.
param(
    [ValidateSet('Create', 'Remove')]
    [string]$Action = 'Create',
    [string]$Root = (Split-Path -Parent $PSScriptRoot)
)
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop 'AutoServer AI.lnk'

if ($Action -eq 'Remove') {
    if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force }
    exit 0
}

$target = Join-Path $Root 'Start-AutoServer-AI.cmd'
if (-not (Test-Path -LiteralPath $target)) {
    [Console]::Error.WriteLine("No se encuentra $target")
    exit 1
}
$icon = Join-Path $Root 'assets\autoserver.ico'
$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($lnk)
$sc.TargetPath = $target
$sc.WorkingDirectory = $Root
$sc.Description = 'AutoServer AI'
if (Test-Path -LiteralPath $icon) { $sc.IconLocation = "$icon,0" }
$sc.WindowStyle = 7
$sc.Save()
Write-Output $lnk
exit 0
