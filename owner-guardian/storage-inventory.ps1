param(
  [Parameter(Mandatory=$true)][string]$OutputPath,
  [switch]$Force
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2

# Read-only inventory: no move, copy, delete, ACL or content reads.
if(-not $Force -and (Test-Path -LiteralPath $OutputPath -PathType Leaf)){
  $age=((Get-Date).ToUniversalTime()-(Get-Item -LiteralPath $OutputPath).LastWriteTimeUtc).TotalDays
  if($age -lt 7){Get-Content -LiteralPath $OutputPath -Raw -Encoding UTF8|ConvertFrom-Json;exit 0}
}
$protectedPattern='(?i)(finance|financial|trading|trade|bank|tax|vault|passphrase|password|credential|token|recovery|personal|document|backup)'
$systemNames=@('$RECYCLE.BIN','System Volume Information','Windows','Program Files','Program Files (x86)','ProgramData')
$drives=@()
foreach($letter in @('C','D','E','F','G')){
  $root=$letter+':\'
  if(-not (Test-Path -LiteralPath $root -PathType Container)){continue}
  $volume=$null
  try{$volume=Get-CimInstance Win32_LogicalDisk -Filter ("DeviceID='"+$letter+":'") -ErrorAction Stop}catch{}
  $entries=@();$protected=0;$reparse=0;$errors=@()
  try{
    foreach($item in (Get-ChildItem -LiteralPath $root -Force -ErrorAction Stop)){
      if($systemNames -contains $item.Name){continue}
      $isReparse=($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0
      if($isReparse){$reparse++}
      $isProtected=$item.Name -match $protectedPattern
      if($isProtected){$protected++}
      $entries+=[ordered]@{name=$item.Name;kind=$(if($item.PSIsContainer){'directory'}else{'file'});protected=$isProtected;reparsePoint=$isReparse;lastWriteUtc=$item.LastWriteTimeUtc.ToString('o')}
    }
  }catch{$errors+=('top-level listing unavailable: '+$_.Exception.Message)}
  $drives+=[ordered]@{
    letter=$letter
    label=$(if($volume){[string]$volume.VolumeName}else{''})
    sizeBytes=$(if($volume){[int64]$volume.Size}else{$null})
    freeBytes=$(if($volume){[int64]$volume.FreeSpace}else{$null})
    topLevelEntries=$entries
    protectedMatches=$protected
    reparsePoints=$reparse
    errors=$errors
    classification='unclassified-read-only'
  }
}
$report=[ordered]@{
  schema=1
  generatedAt=(Get-Date).ToUniversalTime().ToString('o')
  mode='read-only-top-level-inventory'
  rootsRequested=@('C','D','E','F','G')
  rules=[ordered]@{fileContentsRead=$false;recursiveScan=$false;filesChanged=$false;protectedNamesFlaggedOnly=$true;driveRolesGuessed=$false}
  drives=$drives
}
$parent=Split-Path -Parent $OutputPath;if($parent){New-Item -ItemType Directory -Path $parent -Force|Out-Null}
$temp=$OutputPath+'.tmp-'+[Guid]::NewGuid().ToString('N');$json=$report|ConvertTo-Json -Depth 8
[IO.File]::WriteAllText($temp,$json,[Text.UTF8Encoding]::new($false));Move-Item -LiteralPath $temp -Destination $OutputPath -Force
$report
