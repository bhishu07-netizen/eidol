# Teach EIDOL's brain who you are (Windows). Uses your NVIDIA GPU if you have one, otherwise the CPU.
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Write-Host ""
Write-Host "   EIDOL . becoming you" -ForegroundColor Yellow
Write-Host "   Fine-tuning a brain on your conversations, corrections and writing. Nothing leaves this computer."
Write-Host "   Keep the laptop plugged in."
Write-Host ""
$VPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $VPy)) { Write-Host "x Run start.bat first." -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }
# keep Windows awake while training
Add-Type -Namespace Eidol -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[Eidol.Power]::SetThreadExecutionState(0x80000001) | Out-Null
& $VPy -m eidol.mirror.train
[Eidol.Power]::SetThreadExecutionState(0x80000000) | Out-Null
Read-Host "Press Enter to close"
