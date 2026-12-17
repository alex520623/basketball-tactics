param([ValidateSet('Viewer','GPU')][string]$Mode='GPU',[string]$LegacyRoot,[string]$DataDir,[string]$ImportDir='outputs\web-imports',[string[]]$SeedImport=@(),[ValidateRange(1024,65535)][int]$Port=8025)
$ErrorActionPreference='Stop'
$Root=Split-Path $PSScriptRoot -Parent
Push-Location $Root
try {
 $Py=Join-Path $Root '.venv\Scripts\python.exe'
 if(!(Test-Path $Py)){throw 'Install COURTSIDE first.'}
 $A=@('-m','basketball_tactics.preview','--port',"$Port")
 if($DataDir){$A+=@('--data-dir',[IO.Path]::GetFullPath($DataDir))}
 if($Mode -eq 'GPU'){
  if(!$LegacyRoot){$LegacyRoot=Join-Path (Split-Path $Root -Parent) 'nba_video_analysis_v2'}
  if(!(Test-Path (Join-Path $LegacyRoot '.venv\Scripts\nbacv.exe'))){throw 'CV executable missing.'}
  $A+=@('--legacy-root',[IO.Path]::GetFullPath($LegacyRoot),'--import-dir',[IO.Path]::GetFullPath($ImportDir))
  foreach($Seed in $SeedImport){$A+=@('--seed-import',[IO.Path]::GetFullPath($Seed))}
 } elseif(!$DataDir -or $SeedImport.Count){throw 'Viewer mode requires -DataDir; seed imports require GPU mode.'}
 & $Py @A
 if($LASTEXITCODE -ne 0){throw 'Server failed.'}
} finally {Pop-Location}
