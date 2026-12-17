param([ValidateSet('Viewer','GPU')][string]$Mode='Viewer',[string]$LegacyRoot,[switch]$InstallCV,[switch]$Reference)
$ErrorActionPreference='Stop'
$Root=Split-Path $PSScriptRoot -Parent
function Run($Exe,[string[]]$Arguments) { & $Exe @Arguments; if($LASTEXITCODE -ne 0){throw "Command failed: $Exe ($LASTEXITCODE)"} }
Push-Location $Root
try {
 if(!(Test-Path '.venv\Scripts\python.exe')) { Run 'py' @('-3.12','-m','venv','.venv') }
 $Py=Join-Path $Root '.venv\Scripts\python.exe'
 Run $Py @('-c','import sys; assert sys.version_info[:2]==(3,12)')
 if($Reference){Run $Py @('-m','pip','install','-r','deployment/requirements-reference.txt')}
 else {Run $Py @('-m','pip','install','-r','requirements.txt','scipy','yt-dlp[default]')}
 Run $Py @('-m','pip','install','-e','.')
 Run $Py @('-m','pip','check')
 if($Mode -eq 'GPU'){
  if(!$LegacyRoot){$LegacyRoot=Join-Path (Split-Path $Root -Parent) 'nba_video_analysis_v2'}
  $LegacyRoot=[IO.Path]::GetFullPath($LegacyRoot)
  if(!(Test-Path $LegacyRoot)){throw 'Obtain the authorized CV checkout first; see INSTALL.zh-TW.md.'}
  $Commit=& git -C $LegacyRoot rev-parse HEAD
  if($LASTEXITCODE -ne 0 -or $Commit -ne 'b7b115c7ace11348512c0ebfb679b48cad35f1fb'){throw 'CV checkout does not match reference commit.'}
  $CV=Join-Path $LegacyRoot '.venv\Scripts\python.exe'
  if($InstallCV){
   if(Test-Path $CV){throw 'Refusing to modify existing CV environment. Use a fresh checkout.'}
   Run 'py' @('-3.12','-m','venv',(Join-Path $LegacyRoot '.venv'))
   Run $CV @('-m','pip','install','torch==2.11.0','torchvision==0.26.0','--index-url','https://download.pytorch.org/whl/cu128')
   Run $CV @('-m','pip','install','-e',$LegacyRoot,'-c',(Join-Path $Root 'deployment/requirements-cv-reference.txt'))
   Run $CV @('-m','pip','install','-r',(Join-Path $Root 'deployment/requirements-windows-fixes.txt'),'-c',(Join-Path $Root 'deployment/requirements-cv-reference.txt'))
   Run $CV @('-m','pip','check')
  }
  if(!(Test-Path $CV)){throw 'CV environment missing; use -InstallCV only on a fresh authorized checkout.'}
  Write-Host 'Acquire authorized weights and any missing upstream dependencies before testing.'
 }
} finally {Pop-Location}
