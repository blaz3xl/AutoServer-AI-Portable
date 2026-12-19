# Prepara el runtime de Python embebible dentro de la propia carpeta (solo la primera vez).
# Todo queda en <Root>\runtime; no se instala nada en el sistema.
param(
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    [switch]$Quiet
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}

$py = Join-Path $Root 'runtime\python.exe'
if (Test-Path -LiteralPath $py) { exit 0 }

$url = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
$sha = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
$name = 'python-3.12.10-embed-amd64.zip'
$dl = Join-Path $Root 'cache\downloads'
New-Item -ItemType Directory -Force -Path $dl | Out-Null
$zip = Join-Path $dl $name

function Test-Zip {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    try {
        $h = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower()
        return ($h -eq $sha)
    } catch { return $false }
}

if (-not (Test-Zip $zip)) {
    if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue }
    if (-not $Quiet) {
        Write-Host 'AutoServer AI: descargando Python 3.12 (solo la primera vez)...'
        Write-Host 'AutoServer AI: downloading Python 3.12 (first time only)...'
    }
    $ok = $false
    try {
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing -TimeoutSec 180
        $ok = Test-Zip $zip
    } catch { $ok = $false }
    if (-not $ok) {
        try {
            $wc = New-Object System.Net.WebClient
            $wc.DownloadFile($url, $zip)
            $ok = Test-Zip $zip
        } catch { $ok = $false }
    }
    if (-not $ok) {
        Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
        [Console]::Error.WriteLine('No se pudo descargar Python. Comprueba la conexión a Internet e inténtalo de nuevo.')
        [Console]::Error.WriteLine('Could not download Python. Check the Internet connection and try again.')
        exit 1
    }
}

$rt = Join-Path $Root 'runtime'
New-Item -ItemType Directory -Force -Path $rt | Out-Null
$tmp = Join-Path $rt ('.extract-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
try {
    Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
    Get-ChildItem -LiteralPath $tmp -Force | ForEach-Object {
        Move-Item -LiteralPath $_.FullName -Destination (Join-Path $rt $_.Name) -Force
    }
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

# Habilitar Lib\site-packages y las rutas del engine en el archivo ._pth del Python embebible
Get-ChildItem -LiteralPath $rt -Filter 'python*._pth' | ForEach-Object {
    $lines = @(Get-Content -LiteralPath $_.FullName)
    $out = New-Object System.Collections.Generic.List[string]
    $hasSite = $false
    foreach ($l in $lines) {
        if ($l -match '^\s*#\s*import site\s*$') { $out.Add('import site'); $hasSite = $true }
        else { $out.Add($l) }
    }
    if (-not $hasSite) { $out.Add('import site') }
    if (-not ($out | Where-Object { $_ -match 'Lib[\\/]site-packages' })) { $out.Add('Lib\site-packages') }
    # Sin estas rutas, con ._pth presente (ignora PYTHONPATH/cwd), `basalt serve`
    # no encuentra el paquete serve y serve/doctor.py falla al arrancar.
    foreach ($extra in @('../engine', '../engine/serve', '../engine/tools')) {
        if ($out -notcontains $extra) { $out.Add($extra) }
    }
    Set-Content -LiteralPath $_.FullName -Value $out -Encoding ASCII
}
New-Item -ItemType Directory -Force -Path (Join-Path $rt 'Lib\site-packages') | Out-Null

if (-not (Test-Path -LiteralPath $py)) {
    [Console]::Error.WriteLine('No se pudo preparar el runtime de Python.')
    exit 1
}
exit 0
