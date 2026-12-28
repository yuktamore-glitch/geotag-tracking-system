# Run the app on this computer with your own private passwords.
# The first run creates passwords.txt with a random admin password (this file is NOT uploaded to GitHub).
# It is the FIRST password of the user "admin". Later, change it inside the app (click your name in the menu).
# Forgot it?   .venv\Scripts\flask.exe reset-password admin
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
        "ADMIN_PASSWORD=$(New-RandomWord 12)"
    ) | Set-Content -Encoding ascii $file
    Write-Host "Created passwords.txt with a new random password." -ForegroundColor Green
}

foreach ($line in Get-Content $file) {
    if ($line -match "^\s*(ADMIN_PASSWORD)\s*=\s*(.+?)\s*$") {
        Set-Item -Path "env:$($Matches[1])" -Value $Matches[2]
    }
}
if (-not $env:ADMIN_PASSWORD) { throw "passwords.txt needs ADMIN_PASSWORD=..." }

Write-Host "First login: user admin, password in passwords.txt. Add workers on the Staff page." -ForegroundColor Cyan
& "$PSScriptRoot\.venv\Scripts\python.exe" app.py
