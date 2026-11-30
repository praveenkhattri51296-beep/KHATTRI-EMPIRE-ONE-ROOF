#requires -Version 5.0
<#
  CH1 Owner Consent Signer — ek hi script, sab kuch automatic
  ---------------------------------------------------------
  Yeh script:
    1. Aapse kuch simple sawaal poochega (kitne din valid, kitne uploads, kaunse slots)
    2. consent.json khud banayega (exact format jo system ko chahiye)
    3. owner-priv.pem se usse sign karega (openssl khud dhoondh lega)
    4. consent.json + consent.sig do files banayega, upload-ready

  Zaroorat: owner-priv.pem isi folder mein honi chahiye (jahan se yeh script chal rahi hai).
  Private key kabhi is script se bahar nahi jaati, kahin upload nahi hoti.
#>

$ErrorActionPreference = "Stop"

function Find-OpenSSL {
    $fromPath = Get-Command openssl.exe -ErrorAction SilentlyContinue
    if ($fromPath) { return $fromPath.Source }
    $candidates = @(
        "C:\Program Files\OpenSSL-Win64\bin\openssl.exe",
        "C:\Program Files\OpenSSL\bin\openssl.exe",
        "C:\Program Files (x86)\OpenSSL-Win64\bin\openssl.exe"
    )
    foreach ($c in $candidates) { if (Test-Path $c) { return $c } }
    $found = Get-ChildItem -Path "C:\Program Files*" -Recurse -Filter "openssl.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { return $found.FullName }
    throw "openssl.exe nahi mila. Pehle install karo: winget install -e --id ShiningLight.OpenSSL.Light"
}

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PrivKeyPath = Join-Path $ScriptDir "owner-priv.pem"
if (-not (Test-Path $PrivKeyPath)) {
    Write-Host "GALTI: owner-priv.pem is folder mein nahi mili ($ScriptDir)." -ForegroundColor Red
    Write-Host "Yeh script usi folder mein rakho jahan owner-priv.pem hai." -ForegroundColor Yellow
    exit 1
}

$openssl = Find-OpenSSL
Write-Host "OpenSSL mil gaya: $openssl" -ForegroundColor Green

# ---- Fixed, known-safe values (CH1 channel + per-slot hashes, already locked in repo) ----
$ChannelId = "UCuy4vdFV3fHUmbhXCKmSHtg"
$AllSlots = @{
    "S01_A"    = @{ video = "f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f0641"; thumb = "dd329ec7c80ea2577315fa8c54bce1a8ac4bfc7ea2582dd41f466f959e06e1f3" }
    "S02_B"    = @{ video = "e1d618a748ac32fcd545b5a2f925e49340bf2519cfef8e617a2d5e6ccdfa7bd3"; thumb = "d7d4bf865cdc8b2ce5f0527629e26fa16f27838615c296948a4009b9abb80483" }
    "S03_C"    = @{ video = "a49e12dea5b5a09a67b365cee0cd3fbe554c3e72229d01fed353ceb18403b3e2"; thumb = "759b233c9718711019d10631e300a6f597d4838e17c4625f6adc9cdded73bfe5" }
    "S04_NEW"  = @{ video = "a894b726254697328c5ff07983f0b94ef42f8f8bce92710133da67a2ee0e7c0c"; thumb = "0167d6c0d7a9f3f019b9617124d433f1a4386b8121d5b9d92bab7b49ccee2b4b" }
    "S05_NEW"  = @{ video = "abfc613b372f9aecca3eaf08eb746503824c3430edf466767b5f09fb7f54486d"; thumb = "f754f000c95f61ddce1e4fdced224348703d7b5020d420f2f785cf6579106652" }
    "L01_NEW"  = @{ video = "9e1e1e4d4de1a5f09aeecc204921e8d32f066aa07fe7129d5b8116634317a2e8"; thumb = "7d3db134694bd211c0f42864fab4f2a639219891541df8d9cc64d26f4cd61331" }
}

Write-Host ""
Write-Host "Available slots: $($AllSlots.Keys -join ', ')" -ForegroundColor Cyan
$slotInput = Read-Host "Kaunse slots authorize karne hain? (comma-separated, ya 'all')"
if ($slotInput.Trim().ToLower() -eq "all") {
    $chosenSlots = @($AllSlots.Keys)
} else {
    $chosenSlots = $slotInput.Split(",") | ForEach-Object { $_.Trim() } | Where-Object { $AllSlots.ContainsKey($_) }
}
if ($chosenSlots.Count -eq 0) { throw "Koi valid slot select nahi hua." }

$days = Read-Host "Kitne din ke liye valid rakhna hai? (e.g. 30)"
$maxUploads = Read-Host "Max kitne uploads allow karne hain is window mein? (e.g. 6)"

$notBefore = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$expiresAt = (Get-Date).ToUniversalTime().AddDays([int]$days).ToString("yyyy-MM-ddTHH:mm:ssZ")
$authId = [guid]::NewGuid().ToString()

$perSlotSha = @{}
$perThumbSha = @{}
foreach ($s in $chosenSlots) {
    $perSlotSha[$s] = $AllSlots[$s].video
    $perThumbSha[$s] = $AllSlots[$s].thumb
}

$consent = [ordered]@{
    authorization_id          = $authId
    owner_id                  = "praveen-khattri-owner"
    channel_id                = $ChannelId
    slot_ids                  = $chosenSlots
    not_before_utc             = $notBefore
    expires_at_utc              = $expiresAt
    max_uploads                = [int]$maxUploads
    per_slot_sha256             = $perSlotSha
    per_slot_thumbnail_sha256   = $perThumbSha
    trading_finance_access      = $false
    delete_authorized           = $false
    wipe_authorized              = $false
    cross_pillar_assets          = $false
}

$consentPath = Join-Path $ScriptDir "consent.json"
$sigPath = Join-Path $ScriptDir "consent.sig"

# Compact JSON, UTF-8 no BOM — exact bytes matter for the signature.
$json = $consent | ConvertTo-Json -Depth 5 -Compress
[System.IO.File]::WriteAllText($consentPath, $json, (New-Object System.Text.UTF8Encoding $false))

Write-Host ""
Write-Host "consent.json bana diya. Ab sign kar rahe hain..." -ForegroundColor Cyan
& $openssl pkeyutl -sign -inkey $PrivKeyPath -rawin -in $consentPath -out $sigPath
if ($LASTEXITCODE -ne 0) { throw "Signing fail ho gayi. owner-priv.pem check karo." }

Write-Host ""
Write-Host "DONE." -ForegroundColor Green
Write-Host "  consent.json -> $consentPath"
Write-Host "  consent.sig  -> $sigPath"
Write-Host "  Valid: $notBefore se $expiresAt tak, slots: $($chosenSlots -join ', ')"
Write-Host ""
Write-Host "Private key (owner-priv.pem) kahin upload mat karna. consent.json aur consent.sig hi aage use honge." -ForegroundColor Yellow
