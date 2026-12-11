# Adds "Mở bằng Log Lens" to the Explorer menu of .log / .gz files and of folders, for the current Windows
# user (HKCU, no admin). On Windows 11 it is under "Show more options" (Shift+F10).
#   powershell -ExecutionPolicy Bypass -File register-log-lens-menu.ps1
#   powershell -ExecutionPolicy Bypass -File register-log-lens-menu.ps1 -Uninstall
param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$keys = @(
  'HKCU:\Software\Classes\SystemFileAssociations\.log\shell\LogLens',
  'HKCU:\Software\Classes\SystemFileAssociations\.gz\shell\LogLens',
  'HKCU:\Software\Classes\SystemFileAssociations\.out\shell\LogLens',
  'HKCU:\Software\Classes\Directory\shell\LogLens'
)

if ($Uninstall) {
  foreach ($k in $keys) { if (Test-Path $k) { Remove-Item -Path $k -Recurse -Force } }
  Write-Output 'Đã gỡ "Mở bằng Log Lens".'
  return
}

$script = Join-Path $PSScriptRoot 'log-lens-open.ps1'
$page = Join-Path $PSScriptRoot '..\dist\log-lens.html'
if (-not (Test-Path $page)) { throw "Chưa có $page : chạy python build.py trước" }
$cmd = 'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $script + '" "%1"'
foreach ($k in $keys) {
  New-Item -Path "$k\command" -Force | Out-Null
  Set-ItemProperty -Path $k -Name '(default)' -Value 'Mở bằng Log Lens'
  Set-ItemProperty -Path "$k\command" -Name '(default)' -Value $cmd
}
Write-Output 'Đã thêm "Mở bằng Log Lens" cho file .log / .gz / .out và thư mục.'
