# Run every test suite
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location "$root\backend"; uv run python -m pytest -q; Pop-Location
Push-Location "$root\frontend"; npm test; npm run build; Pop-Location
