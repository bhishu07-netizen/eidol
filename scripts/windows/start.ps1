# EIDOL launcher for Windows 10/11 (Intel or AMD, NVIDIA GPU optional). Started by start.bat.
$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root
$env:PYTHONUTF8 = "1"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

Write-Host ""
Write-Host "   E I D O L      a presence" -ForegroundColor Yellow
Write-Host "   ---------------------------"

function Stop-WithMessage($msg) { Write-Host "x $msg" -ForegroundColor Red; Read-Host "Press Enter to close"; exit 1 }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") }
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
# Upgrading: add any new settings from .env.example that your .env doesn't have yet (your values are kept).
$have = (Get-Content ".env" -Encoding UTF8) | ForEach-Object { ($_ -split "=", 2)[0].Trim() }
$add = (Get-Content ".env.example" -Encoding UTF8) | Where-Object { $_ -match "^[A-Z_]+=" -and ($have -notcontains (($_ -split "=", 2)[0])) }
if ($add) { Add-Content -Path ".env" -Value (@("", "# added by the v16.1 update") + $add) -Encoding UTF8 }
function Get-EnvValue($key) {
  $line = Get-Content ".env" -Encoding UTF8 | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
  if ($line) { return ($line -split "=", 2)[1].Trim() } else { return "" }
}
function Set-EnvValue($key, $value) {
  $lines = Get-Content ".env" -Encoding UTF8
  if ($lines -match "^$key=") { $lines = $lines -replace "^$key=.*", "$key=$value" } else { $lines += "$key=$value" }
  [IO.File]::WriteAllLines((Join-Path $Root ".env"), $lines, (New-Object System.Text.UTF8Encoding $false))
}

# ---------- 1. Python 3.10+ ----------
function Find-Python {
  foreach ($v in @("3.12", "3.11", "3.13", "3.10")) {
    try { $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {}
  }
  try {
    $p = & python -c "import sys; print(sys.executable if sys.version_info >= (3,10) else '')" 2>$null
    if ($LASTEXITCODE -eq 0 -and $p -and ($p -notmatch "WindowsApps")) { return $p.Trim() }
  } catch {}
  return $null
}
$Py = Find-Python
if (-not $Py) {
  Write-Host "Installing Python 3.12 (one time)..."
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  Refresh-Path
  $Py = Find-Python
  if (-not $Py) { Stop-WithMessage "Couldn't install Python. Install it from python.org (tick 'Add to PATH'), then run start.bat again." }
}
Write-Host "ok Python $(& $Py --version)"

# ---------- 2. Ollama (runs the brain; uses your NVIDIA GPU automatically if you have one) ----------
function Find-Ollama {
  $c = Get-Command ollama -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  $p = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
  if (Test-Path $p) { return $p }
  return $null
}
$Ollama = Find-Ollama
if (-not $Ollama) {
  Write-Host "Installing Ollama (one time)..."
  winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements
  Refresh-Path
  $Ollama = Find-Ollama
  if (-not $Ollama) { Start-Process "https://ollama.com/download/windows"; Stop-WithMessage "Install Ollama from the page that opened, then run start.bat again." }
}
function Test-Ollama {
  # Ask Ollama directly on 127.0.0.1, skipping any proxy (school, hostel or office proxies can hang localhost calls).
  try {
    $code = & curl.exe -s -o NUL -w "%{http_code}" --noproxy "*" --max-time 3 "http://127.0.0.1:11434/api/tags" 2>$null
    if ("$code" -eq "200") { return $true }
  } catch {}
  try {
    $wc = New-Object System.Net.WebClient; $wc.Proxy = $null
    $wc.DownloadString("http://127.0.0.1:11434/api/tags") | Out-Null; return $true
  } catch { return $false }
}
# Speed (v16.1): flash attention + a compact memory cache let the brain fit fully on a 4 GB GPU.
# These only apply when this script starts Ollama itself. If Ollama was already running, quit it from the
# tray icon (Quit Ollama) and run start.bat again to get them.
$env:OLLAMA_FLASH_ATTENTION = "1"
$env:OLLAMA_KV_CACHE_TYPE = "q8_0"
if (-not (Test-Ollama)) {
  Write-Host "Starting Ollama..."
  $app = Join-Path (Split-Path $Ollama) "ollama app.exe"
  if (Test-Path $app) { Start-Process $app } else { Start-Process $Ollama -ArgumentList "serve" -WindowStyle Hidden }
  for ($i = 0; $i -lt 40 -and -not (Test-Ollama); $i++) { Start-Sleep 1; Write-Host -NoNewline "." }
  Write-Host ""
}
if (-not (Test-Ollama)) { Stop-WithMessage "Ollama didn't start. Open the Ollama app from the Start menu and try again." }
Write-Host "ok Ollama"
function Test-Model($m) { $list = & $Ollama list 2>$null | ForEach-Object { ($_ -split "\s+")[0] }; return ($list -contains $m) -or ($list -contains "$($m):latest") }

# ---------- 3. Brain sized to this laptop ----------
$Model = Get-EnvValue "EIDOL_MODEL"
if (-not $Model) {
  $Ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
  $Vram = 0
  if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    try { $Vram = [math]::Round([int](& nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | Select-Object -First 1) / 1024) } catch {}
  }
  # A 3-7 GB NVIDIA GPU decides first: a model that fits on the GPU is far faster than a bigger one on the CPU.
  # Bigger models are picked in the app's Model menu, not here.
  if ($Vram -ge 3 -and $Vram -le 7) { $Model = "qwen3:4b-instruct" }
  elseif ($Ram -ge 16) { $Model = "qwen3:8b" }
  else { $Model = "qwen3:4b-instruct" }
  $gpuText = ""; if ($Vram -gt 0) { $gpuText = ", $Vram GB NVIDIA GPU" }
  Write-Host "   $Ram GB RAM$gpuText -> brain: $Model"
  Set-EnvValue "EIDOL_MODEL" $Model
}
if (-not (Test-Model $Model)) {
  Write-Host "Downloading EIDOL's brain ($Model), one time..."
  & $Ollama pull $Model
  if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Download failed. Check your internet and retry." }
}
Write-Host "ok Brain $Model"
$Emb = Get-EnvValue "EMBED_MODEL"; if (-not $Emb) { $Emb = "nomic-embed-text" }
if (-not (Test-Model $Emb)) { & $Ollama pull $Emb }
New-Item -ItemType Directory -Force -Path "data" | Out-Null
$Vision = Get-EnvValue "VISION_MODEL"
if ($Vision -and -not (Test-Model $Vision) -and -not (Test-Path "data\.no_eyes")) {
  $a = Read-Host "Give EIDOL eyes ($Vision, ~3 GB) so it can see your screen? [y/N]"
  if ($a -match "^[Yy]") { & $Ollama pull $Vision } else { New-Item "data\.no_eyes" -ItemType File | Out-Null }
}

# ---------- 4. Python parts ----------
$VPy = Join-Path $Root ".venv\Scripts\python.exe"
$Hash = (Get-FileHash -Algorithm SHA1 -InputStream ([IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes((Get-Content requirements.txt, requirements-voice.txt -Raw) -join "")))).Hash
$HashFile = Join-Path $Root ".venv\.req_hash"
if (-not (Test-Path $VPy) -or -not (Test-Path $HashFile) -or ((Get-Content $HashFile -ErrorAction SilentlyContinue) -ne $Hash)) {
  Write-Host "Installing components..."
  if (-not (Test-Path $VPy)) { & $Py -m venv .venv; if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Couldn't create the Python environment." } }
  & $VPy -m pip install -q --upgrade pip
  & $VPy -m pip install -q -r requirements.txt
  if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Install failed. Check your internet." }
  & $VPy -m pip install -q -r requirements-voice.txt
  if ($LASTEXITCODE -ne 0) { Write-Host "! Voice input (Whisper) didn't install. Typing still works." -ForegroundColor Yellow }
  Set-Content -Path $HashFile -Value $Hash
}
Write-Host "ok Components"

# ---------- 5. Who are you? ----------
if (-not (Get-EnvValue "USER_NAME")) {
  $name = Read-Host "What's your name?"
  if ($name) { Set-EnvValue "USER_NAME" $name; if (-not (Get-EnvValue "TWIN_NAMES")) { Set-EnvValue "TWIN_NAMES" $name } }
}
Write-Host ""
Write-Host "   If Windows Firewall asks about Python, allow it on Private networks (that's how your iPad/phone and the"
Write-Host "   ESP32 body reach EIDOL)."
& $VPy server.py
