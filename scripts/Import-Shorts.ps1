# Interactive local importer. Run from repository root.
param(
    [string]$Url,
    [string]$LocalVideo,
    [string]$Legacy = (Join-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) "nba_video_analysis_v2"),
    [ValidateRange(1,180)][int]$MaxDurationSeconds = 30,
    [ValidateRange(1024,65535)][int]$Port = 8022,
    [switch]$Preview
)
$ErrorActionPreference = "Stop"
$repo = (Get-Location).Path
$python = Join-Path $repo ".venv\Scripts\python.exe"
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Run from basketball-tactics with its .venv." }
if (!$Url) { $Url = Read-Host "Paste authorized YouTube Shorts URL" }
if ((Read-Host "Confirm required permission to obtain/process this video (YouTube AND rights holder for download). Type YES") -cne "YES") { throw "Cancelled; no acquisition started." }
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$out = Join-Path $repo "outputs\video-import-$stamp"
$argsList = @("-m","basketball_tactics.video_import","--url",$Url,"--confirm-permission","--legacy-root",$Legacy,"--out",$out,"--max-duration-s","$MaxDurationSeconds")
if ($LocalVideo) { $argsList += @("--local-video",$LocalVideo) } else { $argsList += "--authorized-download" }
& $python @argsList
if ($LASTEXITCODE -ne 0) { throw "Import failed. Inspect $out; no screened result published." }
$receipt = Get-Content -LiteralPath (Join-Path $out "import_manifest.json") -Raw -Encoding UTF8 | ConvertFrom-Json
if ($receipt.status -ne "passed") { throw "Import receipt did not pass." }
$data = Join-Path $out $receipt.viewer_data_dir
Write-Host "JSON: $(Join-Path $out $receipt.outputs.tracking.path)"
Write-Host "Quality receipt: $(Join-Path $out 'import_manifest.json')"
Write-Host "Viewer: http://127.0.0.1:$Port/"
Write-Host ('.\.venv\Scripts\python.exe -m basketball_tactics.preview --data-dir "{0}" --port {1}' -f $data,$Port)
if ($Preview) { & $python -m basketball_tactics.preview --data-dir $data --port $Port }
