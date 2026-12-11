# Handler of idea://open?file=<url-encoded path>&line=<n> links (Log Lens stack traces).
# Registered by register-idea-protocol.ps1; Windows runs it with the link as the only argument.
param([string]$Url)

$ErrorActionPreference = 'Stop'
$ideaExe = (Get-Content -LiteralPath (Join-Path $PSScriptRoot 'idea-path.txt') -Raw).Trim()

function Show-Error([string]$text) {
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show($text, 'Mở trong IntelliJ') | Out-Null
}

try {
  $m = [regex]::Match($Url, '^idea://open/?\?(.*)$')
  if (-not $m.Success) { throw "Link không đúng dạng idea://open?file=...: $Url" }
  $query = @{}
  foreach ($pair in $m.Groups[1].Value -split '&') {
    $k, $v = $pair -split '=', 2
    if ($k) { $query[$k] = [System.Uri]::UnescapeDataString(($v -replace '\+', ' ')) }
  }
  $file = $query['file']
  $line = $query['line']
  # only an existing file and a plain line number: a web page cannot make this run anything else
  if (-not $file -or -not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Không tìm thấy file: $file" }
  $argList = @()
  if ($line -match '^\d{1,7}$') { $argList += @('--line', $line) }
  $argList += (Resolve-Path -LiteralPath $file).ProviderPath
  Start-Process -FilePath $ideaExe -ArgumentList ($argList | ForEach-Object { '"' + $_ + '"' })
} catch {
  Show-Error $_.Exception.Message
}
