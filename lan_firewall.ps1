$ErrorActionPreference = 'Stop'
$log  = Join-Path $PSScriptRoot 'fw_update.log'
$flag = Join-Path $PSScriptRoot 'fw_update.flag'
Remove-Item $flag -ErrorAction SilentlyContinue
Start-Transcript -Path $log -Force | Out-Null

try {
  $port = 8888
  $newName = "Hasaki AI Proxy $port (LAN only)"
  $historyNames = @(
    'Hasaki AI Proxy 6666 (LAN only)',
    'Hasaki AI Proxy 11435 (LAN only)'
  )

  Write-Host 'Removing previous firewall rules for this proxy (if any)...'
  Remove-NetFirewallRule -DisplayName $newName -ErrorAction SilentlyContinue
  foreach ($n in $historyNames) {
    Remove-NetFirewallRule -DisplayName $n -ErrorAction SilentlyContinue
  }

  Write-Host "Adding inbound firewall rule for TCP $port, LocalSubnet only..."
  New-NetFirewallRule -DisplayName $newName `
    -Direction Inbound -Action Allow -Protocol TCP -LocalPort $port `
    -RemoteAddress LocalSubnet -Profile Any | Out-Null

  Write-Host "[OK] Firewall rule added. Port $port is reachable only from the local subnet." -ForegroundColor Green

  $idx = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
          Sort-Object RouteMetric | Select-Object -First 1).InterfaceIndex
  if ($idx) {
    $ip = (Get-NetIPAddress -InterfaceIndex $idx -AddressFamily IPv4 -ErrorAction SilentlyContinue |
           Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1).IPAddress
    if ($ip) {
      Write-Host ''
      Write-Host ('On your phone (same Wi-Fi), open:  http://{0}:{1}/' -f $ip, $port) -ForegroundColor Cyan
    }
  }

  'SUCCESS' | Out-File -FilePath $flag -Encoding ascii
}
catch {
  Write-Host ('[ERROR] ' + $_.Exception.Message) -ForegroundColor Red
  ('ERROR: ' + $_.Exception.Message) | Out-File -FilePath $flag -Encoding utf8
}
finally {
  Stop-Transcript | Out-Null
}
