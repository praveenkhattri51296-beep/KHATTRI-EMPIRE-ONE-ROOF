# Input and output use pipes; no credential is accepted as a command-line argument.
$ErrorActionPreference='Stop'
$mode=$args[0]
$inputText=[Console]::In.ReadToEnd()
if ($mode -eq 'protect') {
  $data=[Text.Encoding]::UTF8.GetBytes($inputText)
  $protected=[Security.Cryptography.ProtectedData]::Protect($data,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
  [Console]::Out.Write([Convert]::ToBase64String($protected))
} elseif ($mode -eq 'unprotect') {
  $data=[Convert]::FromBase64String($inputText.Trim())
  $plain=[Security.Cryptography.ProtectedData]::Unprotect($data,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
  [Console]::Out.Write([Text.Encoding]::UTF8.GetString($plain))
} else {
  throw 'Unknown DPAPI mode'
}
