# Builds "Hunter Tool.exe" and installs it like a normal program.
#
#   powershell -File scripts\build-exe.ps1             build + install
#   powershell -File scripts\build-exe.ps1 -BuildOnly  build only (result in dist\)
#
# Installs to %LOCALAPPDATA%\Programs\Hunter Tool (no admin rights needed),
# with shortcuts in the Start menu and on the desktop.

param([switch]$BuildOnly)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$python = Join-Path $project '.venv\Scripts\python.exe'
$name = 'Hunter Tool'
Set-Location $project

# 1. Create the icon
New-Item -ItemType Directory -Force build | Out-Null
$env:QT_QPA_PLATFORM = 'offscreen'
& $python -c "from PySide6.QtGui import QGuiApplication; app = QGuiApplication([]); from hunter_tool.icon import save_ico; save_ico(r'build\hunter-tool.ico')"
if ($LASTEXITCODE) { throw 'Could not create the icon.' }
Remove-Item Env:QT_QPA_PLATFORM

# 2. Build the exe (a folder instead of a single file: starts much faster)
& $python -m PyInstaller --noconfirm --clean --windowed `
    --name $name `
    --icon (Join-Path $project 'build\hunter-tool.ico') `
    --paths (Join-Path $project 'src') `
    --add-data "$(Join-Path $project 'src\hunter_tool\data\animal_data.json');hunter_tool\data" `
    --add-data "$(Join-Path $project 'src\hunter_tool\data\game_data.json');hunter_tool\data" `
    --distpath dist --workpath build\pyinstaller --specpath build `
    scripts\exe_start.py
if ($LASTEXITCODE) { throw 'PyInstaller failed.' }
Write-Host "Built: dist\$name\$name.exe"
if ($BuildOnly) { return }

# 3. Install
if (Get-Process -Name $name -ErrorAction SilentlyContinue) {
    throw "$name is running. Please close it and run this again."
}
$target = Join-Path $env:LOCALAPPDATA "Programs\$name"
if (Test-Path $target) { Remove-Item $target -Recurse -Force }  # only the old program version, no data
Copy-Item "dist\$name" $target -Recurse
$exe = Join-Path $target "$name.exe"

$shell = New-Object -ComObject WScript.Shell
$links = @(
    (Join-Path ([Environment]::GetFolderPath('Programs')) "$name.lnk"),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) "$name.lnk")
)
foreach ($l in $links) {
    $s = $shell.CreateShortcut($l)
    $s.TargetPath = $exe
    $s.WorkingDirectory = $target
    $s.IconLocation = "$exe,0"
    $s.Description = 'A toolbox for theHunter: Call of the Wild'
    $s.Save()
}
Write-Host "Installed: $exe"
Write-Host 'Shortcuts: Start menu and desktop'
