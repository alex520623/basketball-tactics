# Start the integrated local workbench from the repository root.
param(
    [string]$Legacy = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) "nba_video_analysis_v2"),
    [string]$DataDir,
    [string]$ImportDir = "outputs\web-imports",
    [string[]]$SeedImport = @(),
    [ValidateRange(1,180)][int]$MaxDurationSeconds = 30,
    [ValidateRange(1024,65535)][int]$Port = 8023
)
$ErrorActionPreference = "Stop"
$python = Join-Path (Get-Location).Path ".venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Run from basketball-tactics with its .venv." }
if (!(Test-Path -LiteralPath $Legacy -PathType Container)) { throw "Legacy project is missing: $Legacy" }
if (!$DataDir) {
    foreach ($candidate in @("outputs\named-llm-reviews-20261130","outputs\s1-event-2")) {
        if (Test-Path -LiteralPath (Join-Path $candidate "manifest.json") -PathType Leaf) {
            $DataDir = $candidate
            break
        }
    }
}
$argsList = @("-m","basketball_tactics.preview","--import-dir",$ImportDir,"--legacy-root",$Legacy,"--port","$Port","--max-duration-s","$MaxDurationSeconds")
if ($DataDir) { $argsList += @("--data-dir",$DataDir); Write-Host "Existing collection: $DataDir" }
else { Write-Host "No existing SportVU collection selected; start with the import library." }
foreach ($seed in $SeedImport) { $argsList += @("--seed-import",$seed) }
Write-Host "Open http://127.0.0.1:$Port/ and use Import Video."
& $python @argsList
if ($LASTEXITCODE -ne 0) { throw "COURTSIDE server failed." }
