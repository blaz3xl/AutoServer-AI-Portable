# Regla de firewall de Windows para el acceso LAN de AutoServer AI (solo perfil Privado,
# solo puerto HTTPS y solo el segmento /24 de la red local). Se autoeleva con UAC.
# Salida: código 0 si todo fue bien; el resultado también se escribe en state\firewall.result.json.
param(
    [ValidateSet('Add', 'Remove')]
    [string]$Action = 'Add',
    [int]$Port = 8443,
    [string]$Subnet = '',
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$Elevated
)
$ErrorActionPreference = 'Stop'

function Test-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

$stateDir = Join-Path $Root 'state'
$resultFile = Join-Path $stateDir 'firewall.result.json'
if (-not (Test-Path -LiteralPath $stateDir)) { New-Item -ItemType Directory -Force -Path $stateDir | Out-Null }
if ($Action -eq 'Add' -and (-not $Subnet -or $Subnet -notmatch '^\d{1,3}(\.\d{1,3}){3}/\d{1,2}$')) {
    [Console]::Error.WriteLine('Subred no valida / invalid subnet')
    exit 2
}

if (-not (Test-Admin)) {
    $argsList = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'),
        '-Action', $Action, '-Port', [string]$Port, '-Root', ('"' + $Root + '"'), '-Elevated'
    )
    if ($Action -eq 'Add') { $argsList += @('-Subnet', $Subnet) }
    $argLine = ($argsList -join ' ')
    try {
        $proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $argLine -Verb RunAs -PassThru -WindowStyle Hidden -ErrorAction Stop
        $proc.WaitForExit(100000) | Out-Null
    } catch {
        [Console]::Error.WriteLine('UAC_DENIED: permiso de administrador cancelado / administrator permission cancelled')
        exit 5
    }
    if (Test-Path -LiteralPath $resultFile) {
        try {
            $res = Get-Content -LiteralPath $resultFile -Raw | ConvertFrom-Json
            Remove-Item -LiteralPath $resultFile -Force -ErrorAction SilentlyContinue
            if ($res.ok) { exit 0 }
            if ($res.error) { [Console]::Error.WriteLine([string]$res.error) }
            exit 1
        } catch { }
    }
    exit 1
}

# --- Proceso elevado ---
$rule = "AutoServerAI-Portable-$Port"
$result = @{ ok = $false; action = $Action; rule = $rule; port = $Port; subnet = $Subnet }
try {
    $existing = @(Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue)
    foreach ($r in $existing) { Remove-NetFirewallRule -Name $r.Name -ErrorAction SilentlyContinue | Out-Null }
    if ($Action -eq 'Add') {
        New-NetFirewallRule -DisplayName $rule -Direction Inbound -Action Allow -Protocol TCP `
            -LocalPort $Port -Profile Private -RemoteAddress $Subnet -Enabled True `
            -Description 'AutoServer AI (portable): API HTTPS solo en la red local privada / local private network only' | Out-Null
    }
    $result.ok = $true
} catch {
    $result.error = $_.Exception.Message
}
try {
    ($result | ConvertTo-Json -Compress) | Set-Content -LiteralPath $resultFile -Encoding UTF8
} catch { }
if ($result.ok) { exit 0 }
[Console]::Error.WriteLine([string]$result.error)
exit 1
