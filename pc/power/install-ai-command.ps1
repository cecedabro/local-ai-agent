# Run once in a normal (not elevated) PowerShell from this folder:  .\install-ai-command.ps1
# - Copies ai.cmd to %LOCALAPPDATA%\ai\bin and puts that folder on your user PATH, so `ai off`, `ai on`,
#   `ai status`, `ai help` work in any new PowerShell or cmd window. ai.ps1 (for the shortcuts) goes one
#   folder up, off the PATH: PowerShell would pick a .ps1 over the .cmd and trip over the execution policy.
# - Start menu folder "AI" with "AI off", "AI on" and "AI status"; "AI off" and "AI on" also on the desktop.
# Run it again after pulling a new version. Needs ai-ctl in WSL (setup-wsl.sh installs it).
param([string]$Distro = 'Ubuntu')
$ErrorActionPreference = 'Stop'

$aiDir = Join-Path $env:LOCALAPPDATA 'ai'
$bin = Join-Path $aiDir 'bin'
New-Item -ItemType Directory -Force -Path $bin | Out-Null
Copy-Item -Force -Path (Join-Path $PSScriptRoot 'ai.cmd') -Destination $bin
Copy-Item -Force -Path (Join-Path $PSScriptRoot 'ai.ps1') -Destination $aiDir

$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$parts = @($userPath -split ';' | Where-Object { $_ })
if ($parts -notcontains $bin) {
  [Environment]::SetEnvironmentVariable('Path', (($parts + $bin) -join ';'), 'User')
  "Added $bin to your PATH (open a new terminal to use it)."
}

$shell = New-Object -ComObject WScript.Shell
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'AI'
$desktop = [Environment]::GetFolderPath('Desktop')
New-Item -ItemType Directory -Force -Path $menu | Out-Null
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$shortcuts = @(
  @{ Name = 'AI off';    Args = 'off';    Icon = 27;  Desktop = $true  },   # shell32 power icon
  @{ Name = 'AI on';     Args = 'on';     Icon = 137; Desktop = $true  },
  @{ Name = 'AI status'; Args = 'status'; Icon = 23;  Desktop = $false }
)
foreach ($s in $shortcuts) {
  $folders = @($menu); if ($s.Desktop) { $folders += $desktop }
  foreach ($f in $folders) {
    $lnk = $shell.CreateShortcut((Join-Path $f "$($s.Name).lnk"))
    $lnk.TargetPath = $powershell
    $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$aiDir\ai.ps1`" -Distro $Distro -Wait $($s.Args)"
    $lnk.WorkingDirectory = $aiDir
    $lnk.IconLocation = "$env:SystemRoot\System32\shell32.dll,$($s.Icon)"
    $lnk.Description = "ai $($s.Args) (local AI on this PC)"
    $lnk.Save()
  }
}
"Shortcuts: Start menu > AI, and 'AI off' / 'AI on' on the desktop. Try: ai status"
