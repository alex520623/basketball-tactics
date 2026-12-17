param([Parameter(Mandatory)][string]$DataDir,[Parameter(Mandatory)][string]$Destination,[switch]$RightsConfirmed)
$ErrorActionPreference='Stop'
if(!$RightsConfirmed){throw 'Confirm redistribution rights first.'}
if(Test-Path $Destination){throw 'Destination exists.'}
$Source=(Resolve-Path $DataDir).Path
$Manifest=Get-Content (Join-Path $Source 'manifest.json') -Raw | ConvertFrom-Json
if($Manifest.schema_version -ne '0.2.0' -or !$Manifest.clips.Count){throw 'Expected viewer export.'}
# Only basic viewer resources, not raw import jobs or E6 caches.
$Temp=Join-Path $env:TEMP ('courtside-demo-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Temp | Out-Null
try {
 foreach($Entry in $Manifest.clips){
  if($Entry.clip_id -notmatch '^[A-Za-z0-9_-]+$' -or $Entry.path -ne "clips/$($Entry.clip_id).json"){throw 'Invalid clip path'}
  foreach($Prop in @($Entry.PSObject.Properties.Name | Where-Object {$_ -like '*_path'})){ $Entry.PSObject.Properties.Remove($Prop) }
  $F=Join-Path $Source $Entry.path
  if((Get-Item $F).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Link not allowed'}
  New-Item -ItemType Directory -Force -Path (Join-Path $Temp 'clips') | Out-Null
  Copy-Item -LiteralPath $F -Destination (Join-Path $Temp $Entry.path)
 }
 $Json=$Manifest | ConvertTo-Json -Depth 100
 [IO.File]::WriteAllText((Join-Path $Temp 'manifest.json'),$Json,(New-Object Text.UTF8Encoding($false)))
 Compress-Archive -Path "$Temp\*" -DestinationPath $Destination
} finally {Remove-Item -LiteralPath $Temp -Recurse -Force}
