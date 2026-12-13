# `ai` from PowerShell and from the "AI off" / "AI on" / "AI status" shortcuts (install-ai-command.ps1).
# Runs the one implementation, ai-ctl in WSL as root, so the commands match the Mac (`ai help`).
#   powershell -File ai.ps1 off          # or: on, status, cv on, cv off, logs coder, help
#   -Wait  keeps the window open after a shortcut runs: 5 s when it worked, until Enter when it failed.
param(
  [string]$Distro = 'Ubuntu',
  [switch]$Wait,
  [Parameter(ValueFromRemainingArguments = $true)][string[]]$Command
)

if (-not $Command) { $Command = @('help') }
& wsl.exe -d $Distro -u root -- /usr/local/sbin/ai-ctl @Command
$code = $LASTEXITCODE
if ($Wait) {
  if ($code -eq 0) { Start-Sleep -Seconds 5 }
  else { Write-Host ''; Read-Host 'Something went wrong (see above). Press Enter to close' | Out-Null }
}
exit $code
