$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
$entryPoint = Join-Path $projectRoot "src\space_harvester\app.py"

Push-Location $projectRoot
try {
    uv run --with pyinstaller pyinstaller `
        --noconfirm `
        --clean `
        --onefile `
        --console `
        --name SpaceHarvester `
        --paths (Join-Path $projectRoot "src") `
        --collect-all yt_dlp `
        --collect-all faster_whisper `
        --collect-all ctranslate2 `
        $entryPoint
}
finally {
    Pop-Location
}

Write-Host "Created: $projectRoot\dist\SpaceHarvester.exe"
