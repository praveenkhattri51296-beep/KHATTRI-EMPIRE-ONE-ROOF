param(
  [Parameter(Mandatory=$true)][string]$InventoryPath,
  [Parameter(Mandatory=$true)][string]$OutputPath
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2

# Local, read-only decision support. This script never moves, copies, deletes,
# hashes file contents, changes ACLs, or assigns drive roles from a letter alone.
$inventory=Get-Content -LiteralPath $InventoryPath -Raw -Encoding UTF8|ConvertFrom-Json
if([int]$inventory.schema -ne 1 -or [string]$inventory.mode -ne 'read-only-top-level-inventory'){throw 'Unsupported storage inventory schema or mode.'}
if($inventory.rules.filesChanged -ne $false -or $inventory.rules.recursiveScan -ne $false -or $inventory.rules.driveRolesGuessed -ne $false){throw 'Unsafe inventory rules; planning refused.'}
$retiredPattern='(?i)(babloo|jarvis|dashboard[_ -]?v3|arena[_ -]?chat[_ -]?bridge|automation[_ -]?recovery[_ -]?patch)'
$rows=@();$retiredCandidates=0;$protectedHolds=0;$reparseHolds=0;$unclassifiedHolds=0
foreach($drive in @($inventory.drives)){
  $syncRootObserved=[bool](@($drive.topLevelEntries|Where-Object{$_.name -eq 'My Drive'}).Count -gt 0)
  foreach($entry in @($drive.topLevelEntries)){
    $decision='hold-unclassified';$reason='No verified role, content hash, backup and restore evidence.'
    if([bool]$entry.protected){$decision='hold-protected';$reason='Protected-name category; automatic mutation forbidden.';$protectedHolds++}
    elseif([bool]$entry.reparsePoint){$decision='hold-reparse-point';$reason='Link or mount boundary; automatic traversal and mutation forbidden.';$reparseHolds++}
    elseif([string]$drive.letter -eq 'C'){$decision='hold-system-drive';$reason='System-drive top-level item; automatic mutation forbidden.';$unclassifiedHolds++}
    elseif([string]$entry.name -match $retiredPattern){$decision='review-retired-name-candidate';$reason='Name resembles a retired family, but filename alone is not deletion proof.';$retiredCandidates++}
    else{$unclassifiedHolds++}
    $rows+=[ordered]@{drive=[string]$drive.letter;name=[string]$entry.name;kind=[string]$entry.kind;decision=$decision;reason=$reason}
  }
  $drive|Add-Member -NotePropertyName observedSyncRoot -NotePropertyValue $syncRootObserved -Force
}
$plan=[ordered]@{
  schema=1
  generatedAt=(Get-Date).ToUniversalTime().ToString('o')
  sourceGeneratedAt=[string]$inventory.generatedAt
  mode='local-read-only-decision-support'
  mutationAuthorized=$false
  permanentDeletionAuthorized=$false
  driveRolesAssigned=$false
  nextMutationGate=@('owner classification','selected-file SHA256','independent backup','restore test','explicit move destination','recoverable rollback plan')
  counts=[ordered]@{entries=$rows.Count;retiredNameCandidates=$retiredCandidates;protectedHolds=$protectedHolds;reparseHolds=$reparseHolds;unclassifiedOrSystemHolds=$unclassifiedHolds}
  drives=@($inventory.drives|ForEach-Object{[ordered]@{letter=[string]$_.letter;label=[string]$_.label;observedSyncRoot=[bool]$_.observedSyncRoot;role='unclassified'}})
  entries=$rows
  privacy=[ordered]@{localOnly=$true;fileContentsRead=$false;recursiveScan=$false;credentialsRead=$false}
}
$parent=Split-Path -Parent $OutputPath;if($parent){New-Item -ItemType Directory -Path $parent -Force|Out-Null}
$temp=$OutputPath+'.tmp-'+[Guid]::NewGuid().ToString('N');$json=$plan|ConvertTo-Json -Depth 10
[IO.File]::WriteAllText($temp,$json,[Text.UTF8Encoding]::new($false));Move-Item -LiteralPath $temp -Destination $OutputPath -Force
$plan
