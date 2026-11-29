# Installs the Jorah card import (jorah-card-import.ps1) for the Windows user who runs this,
# without admin rights. See docs/runbooks/video-card-import.md.
#
#   install-card-import.ps1            show what it will do, ask, then install and start it
#   install-card-import.ps1 -Preview   only show what it would do
#   install-card-import.ps1 -Startup   use a Startup-folder shortcut instead of a logon task
#   install-card-import.ps1 -Undo      stop it and remove the task, shortcut and copied scripts
#                                      (the log and import records stay unless -Purge)
#
# It copies the two scripts to %LOCALAPPDATA%\Jorah\card-import\ and registers the task
# "Jorah Card Import": at your logon, as you, with limited rights, hidden, no time limit,
# restarted if it stops. Nothing here needs or asks for admin rights.
param([switch]$Preview, [switch]$Startup, [switch]$Undo, [switch]$Purge, [switch]$Yes)

$ErrorActionPreference = 'Stop'
$TaskName = 'Jorah Card Import'
$Dir = Join-Path $env:LOCALAPPDATA 'Jorah\card-import'
$Files = @('JorahCardImport.psm1', 'jorah-card-import.ps1')
$Main = Join-Path $Dir 'jorah-card-import.ps1'
$Link = Join-Path ([Environment]::GetFolderPath('Startup')) 'Jorah Card Import.lnk'
$PsExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$PsArgs = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Main`""
# The signed-in identity, not %USERDOMAIN%: over ssh that is WORKGROUP, which no account maps to.
$User = [Security.Principal.WindowsIdentity]::GetCurrent().Name

function Confirm-Step([string]$Question) {
    if ($Yes) { return $true }
    $a = Read-Host "$Question [y/N]"
    return ($a -match '^(y|yes)$')
}

function Stop-Watcher {
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($t) { Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*$Main*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($Undo) {
    Write-Host 'This will:'
    Write-Host "  stop the card import and remove the task '$TaskName' (if registered)"
    Write-Host "  remove the shortcut $Link (if present)"
    foreach ($f in $Files) { Write-Host "  delete $(Join-Path $Dir $f)" }
    if ($Purge) { Write-Host "  delete $Dir with its log and import records" }
    else { Write-Host "  keep the log and import records in $Dir" }
    Write-Host 'Files on the card and in the PC intake are not touched.'
    if ($Preview) { return }
    if (-not (Confirm-Step 'Remove it?')) { Write-Host 'Nothing changed.'; return }
    Stop-Watcher
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
    if (Test-Path -LiteralPath $Link) { Remove-Item -LiteralPath $Link -Force }
    foreach ($f in $Files) {
        $p = Join-Path $Dir $f
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force }
    }
    if ($Purge -and (Test-Path -LiteralPath $Dir)) { Remove-Item -LiteralPath $Dir -Recurse -Force }
    Write-Host 'Removed.'
    return
}

foreach ($f in $Files) {
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot $f))) { throw "missing $f next to this installer" }
}
Write-Host 'This will:'
foreach ($f in $Files) { Write-Host "  copy $f from $PSScriptRoot to $Dir" }
if ($Startup) {
    Write-Host "  create the shortcut $Link"
    Write-Host '  (it starts at your next sign-in; this run starts it now as well)'
} else {
    Write-Host "  register the scheduled task '$TaskName' for ${User}:"
    Write-Host '    trigger: at your logon; runs only while you are signed in, limited rights (no admin)'
    Write-Host '    no time limit, runs on battery, restarts every minute up to 3 times if it stops'
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Write-Host '    (a task of that name exists and will be replaced)'
    }
    Write-Host '  start the task now'
}
Write-Host "  command: $PsExe $PsArgs"
Write-Host 'It watches for an exFAT card named JORAH STORAGE and copies its clips to'
Write-Host '\\wsl.localhost\jorah\srv\jorah-media\incoming\. Undo: install-card-import.ps1 -Undo'
if ($Preview) { return }
if (-not (Confirm-Step 'Install it?')) { Write-Host 'Nothing changed.'; return }

Stop-Watcher
[void][IO.Directory]::CreateDirectory($Dir)
foreach ($f in $Files) { Copy-Item -Force -LiteralPath (Join-Path $PSScriptRoot $f) -Destination (Join-Path $Dir $f) }
# Copied from the WSL share, the files can carry a zone mark; they are now local copies we reviewed.
foreach ($f in $Files) { Unblock-File -LiteralPath (Join-Path $Dir $f) -ErrorAction SilentlyContinue }

if ($Startup) {
    $sh = New-Object -ComObject WScript.Shell
    $lnk = $sh.CreateShortcut($Link)
    $lnk.TargetPath = $PsExe
    $lnk.Arguments = $PsArgs
    $lnk.WorkingDirectory = $Dir
    $lnk.WindowStyle = 7
    $lnk.Save()
    Start-Process -FilePath $PsExe -ArgumentList $PsArgs -WindowStyle Hidden
} else {
    $action = New-ScheduledTaskAction -Execute $PsExe -Argument $PsArgs -WorkingDirectory $Dir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
    $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Principal $principal -Settings $settings -Force `
        -Description 'Copies a JORAH STORAGE card into the Jorah media intake, checks it and ejects it.' | Out-Null
    Start-ScheduledTask -TaskName $TaskName
}
Write-Host "Installed. Log: $(Join-Path $Dir 'card-import.log')"
