<#
.SYNOPSIS
  One-time setup of the restricted Windows account that runs student code.

.DESCRIPTION
  Close .env in any editor first: an editor that saves its older copy
  afterwards would overwrite the new password.

  Run in PowerShell opened with "Run as administrator", from the project folder:

      powershell -ExecutionPolicy Bypass -File tools\setup_runner.ps1

  It:
    1. creates (or resets) the local account "labrunner" with a long random password
       and hides it from the sign-in screen,
    2. copies Python into C:\LabRunner\python (the account cannot read your user folder),
    3. creates C:\LabRunner\work\slot0..slotN, the only folders the account can write to,
    4. blocks the account from reading the project folder (.env, code, venv),
    5. adds Windows Firewall rules that block network access for the programs
       student code runs as (that Python, Java, and the compiled C/C++ programs),
    6. writes LAB_RUNNER_USER / LAB_RUNNER_PASSWORD / LAB_RUNNER_HOME into .env.

  Nobody needs to know the password: the app reads it from .env.
  Safe to run again (for example after installing a new Java).
  To undo everything:  tools\setup_runner.ps1 -Uninstall
#>
#Requires -RunAsAdministrator
param(
    [string]$ProjectDir = (Split-Path -Parent $PSScriptRoot),
    [string]$RunnerHome = 'C:\LabRunner',
    [string]$UserName = 'labrunner',
    [string]$ServerUser = "$env:USERDOMAIN\$env:USERNAME",
    [int]$Slots = 8,
    [string]$PythonHome = '',
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$FirewallGroup = 'Lab Runner'
$EnvFile = Join-Path $ProjectDir '.env'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Set-EnvValues([hashtable]$Values, [switch]$Remove) {
    $lines = @()
    if (Test-Path $EnvFile) { $lines = [IO.File]::ReadAllLines($EnvFile, $Utf8NoBom) }
    $lines = @($lines | Where-Object { $line = $_; -not ($Values.Keys | Where-Object { $line -like "$_=*" }) })
    if (-not $Remove) { foreach ($k in $Values.Keys) { $lines += "$k=$($Values[$k])" } }
    [IO.File]::WriteAllLines($EnvFile, [string[]]$lines, $Utf8NoBom)
}

if ($Uninstall) {
    Write-Host "Removing the lab runner setup..."
    Get-NetFirewallRule -Group $FirewallGroup -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    if (Test-Path $ProjectDir) { icacls $ProjectDir /remove:d $UserName | Out-Null }
    if (Get-LocalUser -Name $UserName -ErrorAction SilentlyContinue) { Remove-LocalUser -Name $UserName }
    Remove-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList' -Name $UserName -ErrorAction SilentlyContinue
    if (Test-Path $RunnerHome) { Remove-Item -Recurse -Force $RunnerHome }
    Set-EnvValues @{ LAB_RUNNER_USER = ''; LAB_RUNNER_PASSWORD = ''; LAB_RUNNER_HOME = '' } -Remove
    Write-Host "Done. Restart the lab server."
    return
}

if (-not (Test-Path (Join-Path $ProjectDir 'app.py'))) { throw "app.py not found in $ProjectDir. Run this from the project folder." }

# --- Which Python to copy: the one the project's venv was made from ---
if (-not $PythonHome) {
    $cfg = Join-Path $ProjectDir 'venv\pyvenv.cfg'
    if (-not (Test-Path $cfg)) { throw "venv\pyvenv.cfg not found; pass -PythonHome <folder of python.exe>." }
    $PythonHome = ((Get-Content $cfg | Where-Object { $_ -match '^\s*home\s*=' }) -split '=', 2)[1].Trim()
}
if (-not (Test-Path (Join-Path $PythonHome 'python.exe'))) { throw "python.exe not found in $PythonHome" }

# --- 1. The account ---
$bytes = New-Object byte[] 30
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$plain = ([Convert]::ToBase64String($bytes) -replace '[+/=]', '') + 'aA1-'
$secure = ConvertTo-SecureString $plain -AsPlainText -Force
if (Get-LocalUser -Name $UserName -ErrorAction SilentlyContinue) {
    Set-LocalUser -Name $UserName -Password $secure -PasswordNeverExpires $true -AccountNeverExpires
    Write-Host "Account '$UserName' existed: password reset."
} else {
    New-LocalUser -Name $UserName -Password $secure -PasswordNeverExpires -UserMayNotChangePassword `
        -AccountNeverExpires -Description 'Runs student programs for the lab app' | Out-Null
    Write-Host "Account '$UserName' created."
}
# Unlock it, in case failed sign-ins with an old password locked it
Get-CimInstance Win32_UserAccount -Filter "LocalAccount=True AND Name='$UserName'" |
    Where-Object { $_.Lockout } | Set-CimInstance -Property @{ Lockout = $false }
# Members of Users (by SID, so it works on any Windows language) may start programs
try { Add-LocalGroupMember -SID 'S-1-5-32-545' -Member $UserName -ErrorAction Stop } catch { }
$hide = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList'
New-Item -Path $hide -Force | Out-Null
New-ItemProperty -Path $hide -Name $UserName -Value 0 -PropertyType DWord -Force | Out-Null

# --- 2 & 3. Folders ---
New-Item -ItemType Directory -Force -Path $RunnerHome | Out-Null
Write-Host "Copying Python from $PythonHome ..."
robocopy $PythonHome (Join-Path $RunnerHome 'python') /MIR /NFL /NDL /NJH /NJS /NP /XD (Join-Path $PythonHome 'Lib\site-packages') | Out-Null
if ($LASTEXITCODE -ge 8) { throw "Copying Python failed (robocopy code $LASTEXITCODE)." }
New-Item -ItemType Directory -Force -Path (Join-Path $RunnerHome 'python\Lib\site-packages') | Out-Null

# Only SYSTEM, Administrators and the server's user control C:\LabRunner; the account may read and run
icacls $RunnerHome /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${ServerUser}:(OI)(CI)F" "${UserName}:(OI)(CI)RX" /C /Q | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Setting permissions on $RunnerHome failed." }
# Everything inside simply inherits those permissions (also repairs files from an earlier run)
icacls "$RunnerHome\*" /reset /T /C /Q | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Resetting permissions inside $RunnerHome failed." }
$work = Join-Path $RunnerHome 'work'
New-Item -ItemType Directory -Force -Path $work | Out-Null
$slotDirs = @()
for ($i = 0; $i -lt $Slots; $i++) {
    $slot = Join-Path $work "slot$i"
    New-Item -ItemType Directory -Force -Path $slot | Out-Null
    icacls $slot /grant "${UserName}:(OI)(CI)M" /Q | Out-Null
    $slotDirs += $slot
}

# --- 4. Keep the account out of the project folder ---
icacls $ProjectDir /deny "${UserName}:(OI)(CI)(RX)" /Q | Out-Null
Write-Host "Account '$UserName' can no longer read $ProjectDir."

# --- 5. Firewall: no network for the programs student code runs as ---
Get-NetFirewallRule -Group $FirewallGroup -ErrorAction SilentlyContinue | Remove-NetFirewallRule
$programs = @((Join-Path $RunnerHome 'python\python.exe'), (Join-Path $RunnerHome 'python\pythonw.exe'))
$programs += $slotDirs | ForEach-Object { Join-Path $_ 'main.exe' }
$programs += @(Get-Command java, javaw -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
$programs = $programs | Sort-Object -Unique
foreach ($p in $programs) {
    foreach ($dir in 'Outbound', 'Inbound') {
        New-NetFirewallRule -DisplayName "Lab Runner: block $dir for $p" -Group $FirewallGroup -Direction $dir `
            -Action Block -Program $p -Profile Any | Out-Null
    }
}
Write-Host "Firewall: blocked network access for $($programs.Count) programs."

# --- 6. Tell the app ---
Set-EnvValues @{ LAB_RUNNER_USER = $UserName; LAB_RUNNER_PASSWORD = $plain; LAB_RUNNER_HOME = $RunnerHome }
Remove-Variable plain
Write-Host ""
Write-Host "Done. Restart the lab server; it should print:"
Write-Host "  Student code runs as the restricted account '$UserName'."
