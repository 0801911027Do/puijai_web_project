# PowerShell Script to Start Oracle Autonomous Database Free Container
Param(
    [string]$Runtime = "auto",  # 'docker', 'podman', or 'auto'
    [SecureString]$AdminPassword = "PuijaiAdmin2026!",
    [SecureString]$WalletPassword = "PuijaiWallet2026!"
)

Write-Host "🚀 Preparing to start Oracle Autonomous Database Free Container..." -ForegroundColor Green

# 1. Detect Container Runtime
$cli = $null
if ($Runtime -eq "docker" -or ($Runtime -eq "auto" -and (Get-Command docker -ErrorAction SilentlyContinue))) {
    $cli = "docker"
} elseif ($Runtime -eq "podman" -or ($Runtime -eq "auto" -and (Get-Command podman -ErrorAction SilentlyContinue))) {
    $cli = "podman"
}

if (-not $cli) {
    Write-Host "❌ Neither Docker nor Podman was found in system PATH." -ForegroundColor Red
    Write-Host "Please install Docker Desktop or Podman Desktop, then try again." -ForegroundColor Yellow
    exit 1
}

Write-Host "✅ Container Runtime Detected: $cli" -ForegroundColor Cyan

# 2. Start Container
$containerName = "adb-free"
$imageName = "container-registry.oracle.com/database/adb-free:latest-26ai"

Write-Host "📦 Pulling / Running Oracle ADB container ($imageName)..." -ForegroundColor Cyan

& $cli run -d `
  --name $containerName `
  -p 1521:1522 `
  -p 1522:1522 `
  -p 8443:8443 `
  -p 27017:27017 `
  -e WORKLOAD_TYPE=ATP `
  -e DATABASE_NAME=MYATP `
  -e ADMIN_PASSWORD="$AdminPassword" `
  -e WALLET_PASSWORD="$WalletPassword" `
  --cap-add SYS_ADMIN `
  --device /dev/fuse `
  --volume adb_container_volume:/u01/data `
  $imageName

if ($LASTEXITCODE -eq 0) {
    Write-Host "🎉 Oracle Autonomous Database Container started successfully!" -ForegroundColor Green
    Write-Host ""
    Write-Host "🌐 APEX Dashboard: https://localhost:8443/ords/apex" -ForegroundColor Yellow
    Write-Host "🛠️ Database Actions: https://localhost:8443/ords/sql-developer" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "🔑 Admin Password: $AdminPassword" -ForegroundColor Cyan
    Write-Host "🔑 Wallet Password: $WalletPassword" -ForegroundColor Cyan
} else {
    Write-Host "⚠️ Container launch failed or container '$containerName' is already running." -ForegroundColor Red
}
