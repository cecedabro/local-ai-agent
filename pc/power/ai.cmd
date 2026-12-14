@echo off
rem `ai` on Windows: the same commands as on the Mac (`ai help`). Runs ai-ctl in WSL as root.
rem Installed to %LOCALAPPDATA%\ai\bin (on your PATH) by install-ai-command.ps1.
wsl.exe -d Ubuntu -u root -- /usr/local/sbin/ai-ctl %*
