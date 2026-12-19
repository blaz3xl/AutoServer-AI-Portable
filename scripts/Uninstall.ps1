# Detiene AutoServer AI, quita el acceso directo y la regla de firewall, y borra la carpeta completa.
param([string]$Root = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = 'Continue'
$Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\')

# 1) Detener procesos (servidor, motor, túnel y panel)
$py = Join-Path $Root 'runtime\python.exe'
if (Test-Path -LiteralPath $py) {
    try { & $py -B (Join-Path $Root 'app\cli.py') stop 2>$null | Out-Null } catch {}
}
try {
    $d = Get-Content -LiteralPath (Join-Path $Root 'state\daemon.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($d.pid) { Stop-Process -Id ([int]$d.pid) -Force -ErrorAction SilentlyContinue }
    if ($d.engine_pid) { Stop-Process -Id ([int]$d.engine_pid) -Force -ErrorAction SilentlyContinue }
} catch {}
try {
    $p = Get-Content -LiteralPath (Join-Path $Root 'state\panel.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($p.pid) { Stop-Process -Id ([int]$p.pid) -Force -ErrorAction SilentlyContinue }
} catch {}
try {
    $t = Get-Content -LiteralPath (Join-Path $Root 'state\tunnel.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
    if ($t.pid) { Stop-Process -Id ([int]$t.pid) -Force -ErrorAction SilentlyContinue }
} catch {}
# cloudflared / llama-server / basalt que pertenezcan a esta carpeta
$escaped = [Regex]::Escape($Root)
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ExecutablePath -and ($_.ExecutablePath -match $escaped)
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Milliseconds 600

# 2) Acceso directo del escritorio
try { & (Join-Path $Root 'scripts\Desktop.ps1') -Action Remove -Root $Root 2>$null | Out-Null } catch {}
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'AutoServer AI.lnk'
if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force -ErrorAction SilentlyContinue }

# 3) Regla de firewall (solo si existe; puede pedir UAC)
try {
    $rules = @(Get-NetFirewallRule -DisplayName 'AutoServerAI-Portable-*' -ErrorAction SilentlyContinue)
    if ($rules.Count -gt 0) {
        $port = 8443
        try {
            $fw = Get-Content -LiteralPath (Join-Path $Root 'state\firewall.json') -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
            if ($fw.port) { $port = [int]$fw.port }
        } catch {}
        $fwScript = Join-Path $Root 'scripts\Firewall.ps1'
        if (Test-Path -LiteralPath $fwScript) {
            & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $fwScript -Action Remove -Port $port -Root $Root 2>$null | Out-Null
        }
    }
} catch {}

# 4) Borrar la carpeta completa (desde fuera, tras unos segundos)
$parent = Split-Path -Parent $Root
$temp = $env:TEMP
$cmd = '/d /c timeout /t 2 /nobreak >nul & rmdir /s /q "' + $Root + '"'
Start-Process -FilePath 'cmd.exe' -ArgumentList $cmd -WorkingDirectory $temp -WindowStyle Hidden
Write-Output 'AutoServer AI se ha detenido y su carpeta se borrara en unos segundos.'
Write-Output 'AutoServer AI has been stopped and its folder will be removed in a few seconds.'
exit 0
