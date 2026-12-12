# Starts Hunter Tool visibly on the PC's screen.
#
# Programs started over SSH (e.g. in the VS Code terminal on the Mac) run invisibly
# in the background. So this script starts the app through a scheduled task in your
# signed-in Windows session, and the window appears on the PC.
# Requirement: you are signed in on the PC (the lock screen is fine).

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$taskName = 'HunterTool-Dev-Start'
$pythonw = Join-Path $project '.venv\Scripts\pythonw.exe'

if (-not (Test-Path $pythonw)) {
    Write-Host 'Python environment missing, creating it once ...'
    Push-Location $project
    try { hatch env create } finally { Pop-Location }
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m hunter_tool' -WorkingDirectory $project
# Get the account name straight from Windows: $env:USERDOMAIN is not reliable in SSH sessions
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Start-Sleep -Seconds 3
$result = (Get-ScheduledTaskInfo -TaskName $taskName).LastTaskResult
if ($result -in 0, 267009) {
    Write-Host 'Hunter Tool was started on the PC screen.'
} else {
    Write-Warning "Start failed (code $result)."
}
