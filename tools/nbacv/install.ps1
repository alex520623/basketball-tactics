param([switch]$Cpu, [switch]$Experiments)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$runtime = Join-Path $project '.tools/nbacv'
$upstream = Join-Path $runtime 'upstream'
$revision = 'b7b115c7ace11348512c0ebfb679b48cad35f1fb'
$python = Join-Path $runtime '.venv/Scripts/python.exe'
$basePython = Join-Path $project '.venv/Scripts/python.exe'
$env:UV_CACHE_DIR = Join-Path $runtime 'uv-cache'
$env:HF_HOME = Join-Path $runtime 'hf-cache'
$env:HF_HUB_DISABLE_XET = '1'

function Run-Checked($program, [string[]]$arguments) {
    & $program @arguments
    if ($LASTEXITCODE -ne 0) { throw "$program failed (exit $LASTEXITCODE)." }
}

function Get-Download($uri, $destination) {
    if (Test-Path -LiteralPath $destination -PathType Leaf) { return }
    $partial = $destination + '.part'
    Run-Checked curl.exe @('--fail', '--location', '--retry', '2', '--max-time', '180', '--output', $partial, $uri)
    Move-Item -LiteralPath $partial -Destination $destination
}

if (!(Test-Path -LiteralPath $basePython)) { throw 'Create the main project Python 3.12 .venv first.' }
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
if (!(Test-Path -LiteralPath $upstream)) {
    Run-Checked git @('init', $upstream)
    Run-Checked git @('-C', $upstream, 'remote', 'add', 'origin', 'https://github.com/cyrushadavi1/nba_video_analysis_v2.git')
    Run-Checked git @('-C', $upstream, 'fetch', '--depth', '1', 'origin', $revision)
    Run-Checked git @('-C', $upstream, 'checkout', '--detach', 'FETCH_HEAD')
}
if ((& git -C $upstream rev-parse HEAD) -ne $revision -or $LASTEXITCODE -ne 0) { throw 'Existing upstream checkout differs from the pinned nbacv revision.' }
if (!(Test-Path -LiteralPath $python)) { Run-Checked uv @('venv', '--python', $basePython, (Join-Path $runtime '.venv')) }
$variant = if ($Cpu) { 'cpu' } else { 'cu128' }
Run-Checked uv @('pip', 'install', '--python', $python, '--index-url', "https://download.pytorch.org/whl/$variant", "torch==2.11.0+$variant", "torchvision==0.26.0+$variant")
Run-Checked uv @('pip', 'install', '--python', $python, '-e', $upstream, '-r', (Join-Path $PSScriptRoot 'requirements-windows-fixes.txt'), 'opencv-python==5.1.0.95', 'transformers==5.27.0', 'ultralytics==8.4.231', 'gdown==6.5.2', 'lap==0.5.14')
Run-Checked uv @('pip', 'check', '--python', $python)

$weights = Join-Path $upstream 'models'
New-Item -ItemType Directory -Force -Path $weights | Out-Null
Get-Download 'https://huggingface.co/AnzeZ/basketball-court-yolo11m-pose/resolve/main/best.pt' (Join-Path $weights 'court_yolo11m_pose.pt')
$wasb = Join-Path $weights 'wasb_basketball_best.pth.tar'
if (!(Test-Path -LiteralPath $wasb)) {
    Run-Checked $python @('-m', 'gdown', '--no-cookies', '--timeout', '30', '1nfECuSyJvPUmz3njZCdFERSQQbERt8FU', '-O', ($wasb + '.part'))
    Move-Item -LiteralPath ($wasb + '.part') -Destination $wasb
}
$models = if ($Experiments) { @('yolo11m.pt', 'yolo11x.pt', 'yolo11n-cls.pt') } else { @('yolo11m.pt') }
foreach($model in $models) {
    Get-Download "https://github.com/ultralytics/assets/releases/download/v8.3.0/$model" (Join-Path $upstream $model)
}
Run-Checked $python @('-c', 'from transformers import SiglipModel, SiglipProcessor; SiglipProcessor.from_pretrained("google/siglip-base-patch16-224"); SiglipModel.from_pretrained("google/siglip-base-patch16-224")')

$portable = Join-Path $runtime 'ffmpeg-btbn'
if (!(Get-Command ffprobe -ErrorAction SilentlyContinue) -and !(Get-ChildItem -LiteralPath $portable -Filter ffprobe.exe -Recurse -ErrorAction SilentlyContinue)) {
    New-Item -ItemType Directory -Force -Path $portable | Out-Null
    $archive = Join-Path $portable 'ffmpeg.zip'
    Get-Download 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' $archive
    Expand-Archive -LiteralPath $archive -DestinationPath $portable
}
Run-Checked $python @('-c', 'import torch; print("PyTorch:", torch.__version__, "CUDA:", torch.cuda.is_available())')
