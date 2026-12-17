param([ValidateSet('Viewer','GPU')][string]$Mode='Viewer',[string]$LegacyRoot)
$ErrorActionPreference='Stop'
$Root=Split-Path $PSScriptRoot -Parent
Push-Location $Root
try {
 $Py=Join-Path $Root '.venv\Scripts\python.exe'
 & $Py -c 'import basketball_tactics.preview, numpy, scipy, yt_dlp; print(123)'
 if($LASTEXITCODE){throw 'Main imports failed'}
 & $Py -m pip check
 if($LASTEXITCODE){throw 'Dependency check failed'}
 if($Mode -eq 'GPU'){
  if(!$LegacyRoot){$LegacyRoot=Join-Path (Split-Path $Root -Parent) 'nba_video_analysis_v2'}
  foreach($Tool in @('ffmpeg','ffprobe')){if(!(Get-Command $Tool -ErrorAction SilentlyContinue)){throw "$Tool missing from PATH"}}
  $CV=Join-Path $LegacyRoot '.venv\Scripts\python.exe'
  & $CV -c 'import torch, torchvision, cv2, ultralytics, supervision, nbacv; assert torch.cuda.is_available(); print(torch.__version__, torch.cuda.get_device_name(0))'
  if($LASTEXITCODE){throw 'CV imports or CUDA failed'}
  foreach($File in @('models\court_yolo11m_pose.pt','yolo11m.pt')){if(!(Test-Path (Join-Path $LegacyRoot $File))){throw "Missing authorized weight: $File"}}
  if(!(Test-Path (Join-Path $LegacyRoot '.venv\Scripts\nbacv.exe'))){throw 'nbacv.exe missing'}
 }
 Write-Host 'Environment checks passed; real clip and browser QA still required.'
} finally {Pop-Location}
