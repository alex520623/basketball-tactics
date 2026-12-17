param([Parameter(Mandatory)][string]$Destination)
$ErrorActionPreference='Stop'
$Root=Split-Path $PSScriptRoot -Parent
$Py=Join-Path $Root '.venv/Scripts/python.exe'
& $Py (Join-Path $Root 'deployment/build_release.py') $Root $Destination
if($LASTEXITCODE -ne 0){throw 'Release archive failed'}
