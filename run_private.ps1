# Run the app on this computer with your own private passwords.
# The first run creates passwords.txt with two random passwords (this file is NOT uploaded to GitHub).
# Edit passwords.txt if you want to choose your own, then run this script again.
#
#   .\run_private.ps1
#
# Then share it with VS Code: Ports tab -> Forward a Port -> 5000 -> right-click -> Port Visibility -> Public.

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$file = Join-Path $PSScriptRoot "passwords.txt"

function New-RandomWord([int]$length) {
    $chars = "abcdefghjkmnpqrstuvwxyz23456789".ToCharArray()
    -join (1..$length | ForEach-Object { $chars | Get-Random })
}

if (-not (Test-Path $file)) {
    @(
        "# Passwords for the Geotag Tracking System (keep this file private)",
        "ADMIN_PASSWORD=$(New-RandomWord 12)",
        "TRACKER_KEY=$(New-RandomWord 10)"
    ) | Set-Content -Encoding ascii $file
    Write-Host "Created passwords.txt with new random passwords." -ForegroundColor Green
}

foreach ($line in Get-Content $file) {
    if ($line -match "^\s*(ADMIN_PASSWORD|TRACKER_KEY)\s*=\s*(.+?)\s*$") {
        Set-Item -Path "env:$($Matches[1])" -Value $Matches[2]
    }
}
if (-not $env:ADMIN_PASSWORD -or -not $env:TRACKER_KEY) { throw "passwords.txt needs ADMIN_PASSWORD=... and TRACKER_KEY=..." }

Write-Host "Passwords are in passwords.txt. Manager page: /live    Phone page: /track" -ForegroundColor Cyan
& "$PSScriptRoot\.venv\Scripts\python.exe" app.py
