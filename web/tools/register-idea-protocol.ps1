# Registers idea:// links for the current Windows user (HKCU, no admin) so that Log Lens stack-trace links
# open the file at the line in IntelliJ IDEA.
#   powershell -ExecutionPolicy Bypass -File register-idea-protocol.ps1 [-IdeaExe <path to idea64.exe>]
#   powershell -ExecutionPolicy Bypass -File register-idea-protocol.ps1 -Uninstall
param([string]$IdeaExe, [switch]$Uninstall)

$ErrorActionPreference = 'Stop'
$key = 'HKCU:\Software\Classes\idea'

if ($Uninstall) {
  if (Test-Path $key) { Remove-Item -Path $key -Recurse -Force }
  Write-Output 'Đã gỡ idea:// khỏi tài khoản này.'
  return
}

if (-not $IdeaExe) {
  # the newest IntelliJ IDEA shortcut of the Start menu
  $shell = New-Object -ComObject WScript.Shell
  $IdeaExe = @(
    "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
    "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
  ) | Where-Object { Test-Path $_ } |
    ForEach-Object { Get-ChildItem -Path $_ -Recurse -Filter 'IntelliJ IDEA*.lnk' } |
    Sort-Object Name -Descending |
    ForEach-Object { $shell.CreateShortcut($_.FullName).TargetPath } |
    Where-Object { $_ -and (Test-Path $_) } |
    Select-Object -First 1
}
if (-not $IdeaExe -or -not (Test-Path $IdeaExe)) { throw 'Không tìm thấy idea64.exe: truyền -IdeaExe <đường dẫn>' }

$handler = Join-Path $PSScriptRoot 'open-in-idea.ps1'
Set-Content -LiteralPath (Join-Path $PSScriptRoot 'idea-path.txt') -Value $IdeaExe -Encoding UTF8

New-Item -Path "$key\shell\open\command" -Force | Out-Null
Set-ItemProperty -Path $key -Name '(default)' -Value 'URL:IntelliJ IDEA (Log Lens)'
Set-ItemProperty -Path $key -Name 'URL Protocol' -Value ''
$cmd = 'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $handler + '" "%1"'
Set-ItemProperty -Path "$key\shell\open\command" -Name '(default)' -Value $cmd
Write-Output "Đã đăng ký idea:// -> $IdeaExe"
