# Build the UI (if needed) and start the platform on http://127.0.0.1:8800
param([switch]$Rebuild, [string]$EnvFile)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if ($Rebuild -or -not (Test-Path "$root\frontend\dist\index.html")) {
    Push-Location "$root\frontend"; npm ci; npm run build; Pop-Location
}
Push-Location "$root\backend"
uv sync
$uvArgs = @("run", "python", "-m", "app")
if ($EnvFile) { $uvArgs += @("--env-file", $EnvFile) }
Start-Process "http://127.0.0.1:8800"
& uv @uvArgs
Pop-Location
