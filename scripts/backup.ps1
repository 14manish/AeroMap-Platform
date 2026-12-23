param(
  [string]$BackupDir = ".\backups\$(Get-Date -Format 'yyyyMMdd_HHmmss')"
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

if (Test-Path ".\database\users.db") {
  Copy-Item ".\database\users.db" "$BackupDir\users.db" -Force
  Write-Host "Backed up SQLite DB to $BackupDir\users.db"
}
if (Test-Path ".\storage") {
  Compress-Archive -Path ".\storage\*" -DestinationPath "$BackupDir\storage.zip" -Force
  Write-Host "Backed up storage to $BackupDir\storage.zip"
}
Write-Host "Backup complete: $BackupDir"
