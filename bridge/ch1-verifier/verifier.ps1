param(
  [Parameter(Mandatory=$true)][ValidateSet('probe','setup','poll','status')][string]$Mode,
  [Parameter(Mandatory=$true)][string]$StatePath,
  [string]$OAuthPath=''
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version 2
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
Add-Type -AssemblyName System.Security
Add-Type -AssemblyName System.Web

$ExpectedHandle='@unfortunatelyhuman_'
$DriveScope='https://www.googleapis.com/auth/drive.file'
$YouTubeScope='https://www.googleapis.com/auth/youtube.readonly'
$DriveApi='https://www.googleapis.com/drive/v3'
$YouTubeApi='https://www.googleapis.com/youtube/v3'
$ClientFile=Join-Path $StatePath 'client.dpapi'
$DriveTokenFile=Join-Path $StatePath 'drive.dpapi'
$YouTubeTokenFile=Join-Path $StatePath 'youtube.dpapi'
$ConfigFile=Join-Path $StatePath 'config.json'
$LogFile=Join-Path $StatePath 'verifier.log'
$LockFile=Join-Path $StatePath 'poll.lock'

function ConvertTo-Base64Url([byte[]]$Bytes) {
  return ([Convert]::ToBase64String($Bytes).TrimEnd('=')).Replace('+','-').Replace('/','_')
}
function New-RandomBytes([int]$Count) {
  $bytes=New-Object byte[] $Count
  $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
  try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
  return $bytes
}
function Write-SafeNote([string]$Message) {
  $safe=($Message -replace '[\r\n]+',' ').Trim()
  if ($safe.Length -gt 240) { $safe=$safe.Substring(0,240) }
  Add-Content -LiteralPath $LogFile -Value ((Get-Date).ToUniversalTime().ToString('o')+' '+$safe) -Encoding UTF8
  Write-Host $safe
}
function Protect-Object([string]$Path,$Value) {
  $plain=[Text.Encoding]::UTF8.GetBytes(($Value|ConvertTo-Json -Depth 20 -Compress))
  try {
    $cipher=[Security.Cryptography.ProtectedData]::Protect($plain,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    [IO.File]::WriteAllText($Path,[Convert]::ToBase64String($cipher),[Text.UTF8Encoding]::new($false))
  } finally { [Array]::Clear($plain,0,$plain.Length) }
}
function Unprotect-Object([string]$Path) {
  if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'Encrypted local authorization is missing.' }
  try {
    $cipher=[Convert]::FromBase64String([IO.File]::ReadAllText($Path).Trim())
    $plain=[Security.Cryptography.ProtectedData]::Unprotect($cipher,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    try { return ([Text.Encoding]::UTF8.GetString($plain)|ConvertFrom-Json -ErrorAction Stop) }
    finally { [Array]::Clear($plain,0,$plain.Length) }
  } catch { throw 'Encrypted authorization cannot be opened by this Windows user.' }
}
function Write-Config($Value) {
  $temp=$ConfigFile+'.tmp'
  [IO.File]::WriteAllText($temp,($Value|ConvertTo-Json -Depth 12),[Text.UTF8Encoding]::new($false))
  Move-Item -LiteralPath $temp -Destination $ConfigFile -Force
}
function Read-Config {
  if (-not (Test-Path -LiteralPath $ConfigFile -PathType Leaf)) { return $null }
  try { $config=Get-Content -LiteralPath $ConfigFile -Raw -Encoding UTF8|ConvertFrom-Json -ErrorAction Stop }
  catch { throw 'Local identity configuration is corrupt; refusing to replace it.' }
  if ($config.version -ne 1 -or $config.expectedHandle -ne $ExpectedHandle -or [string]$config.bridgeCode -notmatch '^[a-f0-9]{16}$') {
    throw 'Local identity configuration is invalid; refusing to replace it.'
  }
  return $config
}
function Get-OAuthClient {
  $document=Unprotect-Object $ClientFile
  if (-not $document.installed.client_id) { throw 'Encrypted Desktop OAuth client is invalid.' }
  return $document.installed
}
function Invoke-RestSafe([string]$Uri,[string]$Method='GET',$Headers=$null,$Body=$null,[string]$ContentType='') {
  try {
    $parameters=@{Uri=$Uri;Method=$Method;UseBasicParsing=$true;TimeoutSec=60;ErrorAction='Stop'}
    if ($Headers) { $parameters.Headers=$Headers }
    if ($null -ne $Body) { $parameters.Body=$Body }
    if ($ContentType) { $parameters.ContentType=$ContentType }
    return Invoke-RestMethod @parameters
  } catch {
    $status='network'
    try { $status=[int]$_.Exception.Response.StatusCode } catch {}
    throw ('Google API request failed safely ('+$status+').')
  }
}
function Get-AccessToken([string]$TokenPath) {
  $token=Unprotect-Object $TokenPath
  $now=[DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
  if ($token.access_token -and [double]$token.expiry -gt ($now+90000)) { return [string]$token.access_token }
  if (-not $token.refresh_token) { throw 'Refresh authorization is missing.' }
  $client=Get-OAuthClient
  $body=@{client_id=[string]$client.client_id;client_secret=[string]$client.client_secret;refresh_token=[string]$token.refresh_token;grant_type='refresh_token'}
  $next=Invoke-RestSafe 'https://oauth2.googleapis.com/token' 'POST' $null $body 'application/x-www-form-urlencoded'
  $next|Add-Member -NotePropertyName refresh_token -NotePropertyValue ([string]$token.refresh_token) -Force
  $next|Add-Member -NotePropertyName expiry -NotePropertyValue ($now+([double]$next.expires_in*1000)) -Force
  Protect-Object $TokenPath $next
  return [string]$next.access_token
}
function Invoke-GoogleGet([string]$TokenPath,[string]$Uri) {
  return Invoke-RestSafe $Uri 'GET' @{Authorization='Bearer '+(Get-AccessToken $TokenPath)}
}
function Invoke-DriveJson([string]$Uri,[string]$Method,$Value) {
  return Invoke-RestSafe $Uri $Method @{Authorization='Bearer '+(Get-AccessToken $DriveTokenFile)} ($Value|ConvertTo-Json -Depth 12 -Compress) 'application/json'
}
function Invoke-OAuth([string]$Scope,[string]$TokenPath,[string]$Label) {
  $client=Get-OAuthClient
  $verifier=ConvertTo-Base64Url (New-RandomBytes 48)
  $sha=[Security.Cryptography.SHA256]::Create()
  try { $challenge=ConvertTo-Base64Url ($sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($verifier))) } finally { $sha.Dispose() }
  $state=([BitConverter]::ToString((New-RandomBytes 24))).Replace('-','').ToLowerInvariant()
  # TcpListener needs no administrator URL reservation. It accepts exactly one
  # loopback OAuth callback and is never exposed on a LAN interface.
  $listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,0)
  $callbackClient=$null
  try {
    $listener.Start()
    $port=([Net.IPEndPoint]$listener.LocalEndpoint).Port
    $redirect="http://127.0.0.1:$port/oauth/"
    $pairs=[ordered]@{client_id=[string]$client.client_id;redirect_uri=$redirect;response_type='code';scope=$Scope;access_type='offline';prompt='consent select_account';state=$state;code_challenge=$challenge;code_challenge_method='S256'}
    $query=($pairs.GetEnumerator()|ForEach-Object{[Uri]::EscapeDataString([string]$_.Key)+'='+[Uri]::EscapeDataString([string]$_.Value)}) -join '&'
    Start-Process ('https://accounts.google.com/o/oauth2/v2/auth?'+$query)
    Write-SafeNote ('Google authorization opened: '+$Label+'.')
    $pending=$listener.BeginAcceptTcpClient($null,$null)
    if (-not $pending.AsyncWaitHandle.WaitOne(300000)) { throw 'Google authorization timed out.' }
    $callbackClient=$listener.EndAcceptTcpClient($pending)
    if (-not ([Net.IPAddress]::IsLoopback(([Net.IPEndPoint]$callbackClient.Client.RemoteEndPoint).Address))) { throw 'Non-loopback OAuth callback was refused.' }
    $stream=$callbackClient.GetStream();$stream.ReadTimeout=15000
    $reader=[IO.StreamReader]::new($stream,[Text.Encoding]::ASCII,$false,1024,$true)
    $first=$reader.ReadLine()
    while(($line=$reader.ReadLine()) -ne $null -and $line -ne '') {}
    if($first -notmatch '^GET\s+([^\s]+)\s+HTTP/1\.[01]$'){throw 'Invalid local OAuth callback.'}
    $callbackUri=[Uri]('http://127.0.0.1'+$Matches[1])
    if($callbackUri.AbsolutePath -ne '/oauth/'){throw 'Unexpected local OAuth callback path.'}
    $parameters=[Web.HttpUtility]::ParseQueryString($callbackUri.Query)
    $message='Authorization received. Return to the secure setup window.';$ok=$true
    if($parameters['state'] -ne $state -or $parameters['error'] -or -not $parameters['code']){$ok=$false;$message='Authorization was refused safely.'}
    $html='<html><body><h2>'+[Net.WebUtility]::HtmlEncode($message)+'</h2></body></html>'
    $payload=[Text.Encoding]::UTF8.GetBytes($html)
    $header=[Text.Encoding]::ASCII.GetBytes("HTTP/1.1 200 OK`r`nContent-Type: text/html; charset=utf-8`r`nContent-Length: $($payload.Length)`r`nConnection: close`r`n`r`n")
    $stream.Write($header,0,$header.Length);$stream.Write($payload,0,$payload.Length);$stream.Flush()
    if(-not $ok){throw 'Google authorization was declined or returned an invalid state.'}
    $body=@{code=[string]$parameters['code'];client_id=[string]$client.client_id;client_secret=[string]$client.client_secret;code_verifier=$verifier;redirect_uri=$redirect;grant_type='authorization_code'}
    $token=Invoke-RestSafe 'https://oauth2.googleapis.com/token' 'POST' $null $body 'application/x-www-form-urlencoded'
    if(-not $token.refresh_token){throw 'Offline refresh authorization is missing.'}
    $grant=Invoke-RestSafe ('https://oauth2.googleapis.com/tokeninfo?access_token='+[Uri]::EscapeDataString([string]$token.access_token))
    $granted=@(([string]$grant.scope -split '\s+')|Where-Object{$_})
    if($granted.Count -ne 1 -or $granted[0] -ne $Scope){throw 'Google returned an unexpected OAuth scope; authorization was refused.'}
    $token|Add-Member -NotePropertyName scope -NotePropertyValue $Scope -Force
    $token|Add-Member -NotePropertyName expiry -NotePropertyValue ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()+([double]$token.expires_in*1000)) -Force
    Protect-Object $TokenPath $token
  } finally { if($callbackClient){$callbackClient.Close()};$listener.Stop() }
}
function Get-Channel([string]$TokenPath=$YouTubeTokenFile) {
  $result=Invoke-GoogleGet $TokenPath ($YouTubeApi+'/channels?part=snippet%2CcontentDetails%2Cstatistics&mine=true')
  if (-not $result.items -or $result.items.Count -ne 1) { throw 'Authorized account does not expose exactly one YouTube channel.' }
  return $result.items[0]
}
function Confirm-Channel($Item,[string]$PinnedId='') {
  $handle=([string]$Item.snippet.customUrl).Trim().ToLowerInvariant()
  if ($handle -and -not $handle.StartsWith('@')) { $handle='@'+$handle }
  if ([string]$Item.id -notmatch '^UC[A-Za-z0-9_-]{22}$' -or $handle -ne $ExpectedHandle) { throw ('Wrong channel selected; expected '+$ExpectedHandle+'.') }
  if ($PinnedId -and [string]$Item.id -ne $PinnedId) { throw 'Channel identity changed; verifier is held.' }
  return [PSCustomObject]@{channelId=[string]$Item.id;channelTitle=[string]$Item.snippet.title;handle=$handle}
}
function Get-RecentUploads($Item) {
  $playlist=[string]$Item.contentDetails.relatedPlaylists.uploads
  if (-not $playlist) { return @() }
  $listing=Invoke-GoogleGet $YouTubeTokenFile ($YouTubeApi+'/playlistItems?part=contentDetails&maxResults=25&playlistId='+[Uri]::EscapeDataString($playlist))
  $ids=@($listing.items|ForEach-Object{[string]$_.contentDetails.videoId}|Where-Object{$_})
  if (-not $ids.Count) { return @() }
  $videos=Invoke-GoogleGet $YouTubeTokenFile ($YouTubeApi+'/videos?part=snippet%2Cstatus&id='+[Uri]::EscapeDataString(($ids -join ',')))
  return @($videos.items|ForEach-Object{[ordered]@{id=[string]$_.id;title=[string]$_.snippet.title;privacy=[string]$_.status.privacyStatus;publishAt=$_.status.publishAt}})
}
function Invoke-Poll {
  $config=Read-Config
  if (-not $config -or -not $config.statusFileId -or -not $config.channelId) { throw 'Setup is incomplete.' }
  $lock=$null
  try {
    try { $lock=[IO.File]::Open($LockFile,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None) }
    catch {
      if ((Test-Path -LiteralPath $LockFile) -and ((Get-Date)-(Get-Item -LiteralPath $LockFile).LastWriteTime).TotalMinutes -gt 3) { Remove-Item -LiteralPath $LockFile -Force; $lock=[IO.File]::Open($LockFile,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None) }
      else { return }
    }
    $item=Get-Channel
    $verified=Confirm-Channel $item ([string]$config.channelId)
    $status=[ordered]@{version=1;bridgeCode=[string]$config.bridgeCode;at=(Get-Date).ToUniversalTime().ToString('o');ready=$true;readOnly=$true;scopes=@('drive.file','youtube.readonly');channelId=$verified.channelId;channelTitle=$verified.channelTitle;handle=$verified.handle;statistics=$item.statistics;recentUploads=@(Get-RecentUploads $item);writesSupported=@()}
    Invoke-DriveJson ('https://www.googleapis.com/upload/drive/v3/files/'+[Uri]::EscapeDataString([string]$config.statusFileId)+'?uploadType=media') 'PATCH' $status|Out-Null
    Write-SafeNote ('Read-only verification healthy for '+$verified.handle+'.')
  } finally { if($lock){$lock.Dispose()};Remove-Item -LiteralPath $LockFile -Force -ErrorAction SilentlyContinue }
}
function Invoke-Setup {
  if (-not $OAuthPath -or -not (Test-Path -LiteralPath $OAuthPath -PathType Leaf)) { throw 'Desktop OAuth JSON is unavailable.' }
  try { $document=Get-Content -LiteralPath $OAuthPath -Raw -Encoding UTF8|ConvertFrom-Json -ErrorAction Stop } catch { throw 'Selected OAuth file is not valid JSON.' }
  if (-not $document.installed.client_id) { throw 'Selected JSON is not a Desktop OAuth client.' }
  if (Test-Path -LiteralPath $ClientFile) { $current=Get-OAuthClient;if($current.client_id -ne $document.installed.client_id){throw 'A different OAuth client is already pinned.'} }
  Protect-Object $ClientFile $document
  $config=Read-Config
  if (-not $config) { $config=[PSCustomObject]@{version=1;bridgeCode=(([BitConverter]::ToString((New-RandomBytes 8))).Replace('-','').ToLowerInvariant());statusFileId=$null;channelId=$null;expectedHandle=$ExpectedHandle} }
  if (-not $config.statusFileId) {
    Invoke-OAuth $DriveScope $DriveTokenFile 'private Drive status file'
    $meta=Invoke-DriveJson ($DriveApi+'/files?fields=id%2Cname') 'POST' ([ordered]@{name='UnfortunatelyHuman-verifier-'+$config.bridgeCode+'.json';mimeType='application/json'})
    $config.statusFileId=[string]$meta.id;Write-Config $config
    Invoke-DriveJson ('https://www.googleapis.com/upload/drive/v3/files/'+[Uri]::EscapeDataString([string]$config.statusFileId)+'?uploadType=media') 'PATCH' ([ordered]@{version=1;bridgeCode=$config.bridgeCode;ready=$false})|Out-Null
  }
  $next=$YouTubeTokenFile+'.next'
  try {
    Invoke-OAuth $YouTubeScope $next ('read-only '+$ExpectedHandle+' verification')
    $item=Get-Channel $next;$verified=Confirm-Channel $item ([string]$config.channelId)
    Move-Item -LiteralPath $next -Destination $YouTubeTokenFile -Force
    $config.channelId=$verified.channelId;Write-Config $config
  } finally { Remove-Item -LiteralPath $next -Force -ErrorAction SilentlyContinue }
  Invoke-Poll
  Write-SafeNote ('READY READ-ONLY: '+$verified.channelTitle+' '+$verified.handle)
}
function Invoke-Probe {
  $probe=Join-Path $StatePath '.powershell-dpapi-probe'
  $marker=[PSCustomObject]@{value='v9-powershell-dpapi-probe'}
  try { Protect-Object $probe $marker;$round=Unprotect-Object $probe;if($round.value -ne $marker.value){throw 'DPAPI round-trip mismatch.'} }
  finally { Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue }
  Write-Host 'POWERSHELL AND DPAPI PREFLIGHT OK'
}

try {
  if (-not [IO.Path]::IsPathRooted($StatePath) -or $StatePath.Contains([char]0)) { throw 'V9 state path is invalid.' }
  New-Item -ItemType Directory -Path $StatePath -Force|Out-Null
  if ($Mode -eq 'probe') { Invoke-Probe }
  elseif ($Mode -eq 'setup') { Invoke-Setup }
  elseif ($Mode -eq 'poll') { Invoke-Poll }
  elseif ($Mode -eq 'status') { $config=Read-Config;if(-not $config){throw 'Verifier is not configured.'};[PSCustomObject]@{configured=$true;bridgeCode=$config.bridgeCode;expectedHandle=$config.expectedHandle;channelId=$config.channelId;readOnly=$true;tokenValuesExposed=$false}|ConvertTo-Json }
  exit 0
} catch {
  $safe=('ERROR: '+($_.Exception.Message -replace '[\r\n]+',' ')).Trim()
  if ($safe.Length -gt 220) {$safe=$safe.Substring(0,220)}
  try { Write-SafeNote $safe } catch { [Console]::Error.WriteLine($safe) }
  exit 1
}
