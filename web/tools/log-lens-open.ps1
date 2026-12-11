# "Mở bằng Log Lens" (Explorer menu): serves dist/log-lens.html and one log file or one folder of logs on
# localhost, opens the default browser on it and stops 15 minutes after the last request ("Theo dõi" polls
# every 2 s, so it lives as long as the page follows the log).
#   powershell -ExecutionPolicy Bypass -File log-lens-open.ps1 <file or folder>
#   -NoBrowser: print the address instead of opening the browser (tests)
param([Parameter(Mandatory = $true)][string]$Path, [switch]$NoBrowser)

$ErrorActionPreference = 'Stop'
$IdleMinutes = 15

function Show-Error([string]$text) {
  Add-Type -AssemblyName System.Windows.Forms
  [System.Windows.Forms.MessageBox]::Show($text, 'Log Lens') | Out-Null
}

function Test-LogName([string]$name) {
  # same rule as isLogName in src/app.js
  return $name -match '\.(log|gz|txt|out)$' -or $name -match '\.log\.[\w.-]+$'
}

try {
  $page = Join-Path $PSScriptRoot '..\dist\log-lens.html' | Resolve-Path | Select-Object -ExpandProperty ProviderPath
  $item = Get-Item -LiteralPath $Path
  if ($item.PSIsContainer) {
    $dir = $item.FullName
    $only = $null # every log file of the folder, also the ones rotated in later
    $label = $item.Name
  } else {
    $dir = $item.DirectoryName
    $only = $item.Name
    $label = $item.Name
  }

  # a free port, and a random token in every path so that no other page can guess the address
  $probe = New-Object System.Net.Sockets.TcpListener ([System.Net.IPAddress]::Loopback, 0)
  $probe.Start(); $port = $probe.LocalEndpoint.Port; $probe.Stop()
  $token = -join ((1..24) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
  $root = "/$token/"
  $listener = New-Object System.Net.HttpListener
  $listener.Prefixes.Add("http://localhost:$port$root")
  $listener.Start()

  $src = $root + 'src/' + [uri]::EscapeDataString($label) + '/'
  $url = "http://localhost:$port${root}log-lens.html?src=" + [uri]::EscapeDataString($src)
  if ($NoBrowser) { [Console]::Out.WriteLine($url); [Console]::Out.Flush() } else { Start-Process $url }

  function Get-LogFiles {
    if ($only) {
      $f = Get-Item -LiteralPath (Join-Path $dir $only) -ErrorAction SilentlyContinue
      if ($f) { return @($f) } else { return @() }
    }
    return @(Get-ChildItem -LiteralPath $dir -File | Where-Object { Test-LogName $_.Name })
  }

  function Send-Text($res, [int]$status, [string]$type, [string]$text) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($text)
    $res.StatusCode = $status
    $res.ContentType = $type
    $res.ContentLength64 = $bytes.Length
    $res.OutputStream.Write($bytes, 0, $bytes.Length)
  }

  function Send-File($req, $res, [string]$file, [string]$type) {
    # FileShare.ReadWrite: the application may be writing to the log right now
    $fs = [System.IO.File]::Open($file, 'Open', 'Read', 'ReadWrite')
    try {
      $len = $fs.Length
      $from = 0
      $range = $req.Headers['Range']
      if ($range -match '^bytes=(\d+)-$' -and [int64]$Matches[1] -le $len) {
        $from = [int64]$Matches[1]
        $res.StatusCode = 206
        $res.AddHeader('Content-Range', "bytes $from-$($len - 1)/$len")
      } else {
        $res.StatusCode = 200
      }
      $res.ContentType = $type
      $res.ContentLength64 = $len - $from
      $fs.Position = $from
      $buf = New-Object byte[] 1048576
      $left = $len - $from
      while ($left -gt 0) {
        $n = $fs.Read($buf, 0, [Math]::Min($buf.Length, $left))
        if ($n -le 0) { break }
        $res.OutputStream.Write($buf, 0, $n)
        $left -= $n
      }
    } finally {
      $fs.Dispose()
    }
  }

  $epoch = [datetime]'1970-01-01Z'
  $last = Get-Date
  while ($listener.IsListening) {
    $pending = $listener.GetContextAsync()
    while (-not $pending.Wait(1000)) {
      if (((Get-Date) - $last).TotalMinutes -ge $IdleMinutes) { $listener.Stop(); return }
    }
    $ctx = $pending.Result
    $last = Get-Date
    $req = $ctx.Request
    $res = $ctx.Response
    $res.AddHeader('Cache-Control', 'no-store')
    try {
      $p = [uri]::UnescapeDataString($req.Url.AbsolutePath)
      if ($p -eq "${root}log-lens.html") {
        Send-File $req $res $page 'text/html; charset=utf-8'
      } elseif ($p.StartsWith($src.Substring(0, $root.Length + 4)) ) {
        $rest = $p.Substring($root.Length + 4) # "<label>/" or "<label>/<file name>"
        $slash = $rest.IndexOf('/')
        $name = if ($slash -ge 0) { $rest.Substring($slash + 1) } else { '' }
        $files = Get-LogFiles
        if ($name -eq '') {
          $list = @($files | ForEach-Object {
            [ordered]@{ name = $_.Name; size = $_.Length; mtime = [int64](($_.LastWriteTimeUtc - $epoch).TotalMilliseconds) }
          })
          Send-Text $res 200 'application/json; charset=utf-8' (ConvertTo-Json -InputObject $list -Compress)
        } else {
          # only a name of the listing: no other path of the disk is reachable
          $hit = $files | Where-Object { $_.Name -eq $name } | Select-Object -First 1
          if ($hit) { Send-File $req $res $hit.FullName 'application/octet-stream' }
          else { Send-Text $res 404 'text/plain' 'not found' }
        }
      } else {
        Send-Text $res 404 'text/plain' 'not found'
      }
    } catch {
      try { $res.StatusCode = 500 } catch {}
    } finally {
      try { $res.Close() } catch {}
    }
  }
} catch {
  Show-Error $_.Exception.Message
}
