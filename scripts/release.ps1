# Builds the download for GitHub: dist\Hunter-Tool-<version>.zip
#
#   powershell -File scripts\release.ps1            build the zip
#   powershell -File scripts\release.ps1 -Publish   build it and create the GitHub release v<version>
#
# The zip holds the folder "Hunter Tool" with the exe, the license files and a short read-me.

param([switch]$Publish)

$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
$python = Join-Path $project '.venv\Scripts\python.exe'
$name = 'Hunter Tool'
Set-Location $project

$version = & $python -c "import sys; sys.path.insert(0, 'src'); import hunter_tool; print(hunter_tool.__version__)"
if ($LASTEXITCODE) { throw 'Could not read the version.' }

# 1. Build the exe folder
& powershell -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'build-exe.ps1') -BuildOnly
if ($LASTEXITCODE) { throw 'Build failed.' }

# 2. Add the license files and a read-me
$folder = Join-Path $project "dist\$name"
Copy-Item LICENSE (Join-Path $folder 'LICENSE.txt')
Copy-Item THIRD_PARTY_NOTICES.md (Join-Path $folder 'THIRD_PARTY_NOTICES.txt')
@"
Hunter Tool $version - a toolbox for theHunter: Call of the Wild (single player)

Start:      double-click "Hunter Tool.exe" in this folder.
            Windows may warn that the app is from an unknown publisher:
            click "More info", then "Run anyway".
Update:     delete this folder and unpack the new version in its place.
Uninstall:  delete this folder. Your backups and logs are in Documents\Hunter Tool.

More: https://github.com/Slash561/hunter-tool
"@ | Out-File (Join-Path $folder 'README.txt') -Encoding utf8

# 3. Zip it
$zip = Join-Path $project "dist\Hunter-Tool-$version.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $folder -DestinationPath $zip
$mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "Zip: $zip ($mb MB)"
if (-not $Publish) { return }

# 4. GitHub release (needs the GitHub CLI, logged in)
$gh = (Get-Command gh -ErrorAction SilentlyContinue).Source
if (-not $gh) { $gh = 'C:\Program Files\GitHub CLI\gh.exe' }
$notes = Join-Path $project 'build\release-notes.md'
$text = @"
**Download:** ``Hunter-Tool-$version.zip`` below. Unpack it anywhere and double-click ``Hunter Tool.exe``.
No installation and no Python needed.

Windows may warn that the app is from an unknown publisher: click **More info**, then **Run anyway**.
Single player only. See the [README](https://github.com/Slash561/hunter-tool#readme) for what it does.
"@
[IO.File]::WriteAllText($notes, $text)  # UTF-8 without BOM (Out-File would add one)
& $gh release create "v$version" $zip --title "Hunter Tool $version" --notes-file $notes
if ($LASTEXITCODE) { throw 'Could not create the release.' }
Write-Host "Released v$version"
