<#
  TransV setup (Windows)
  - Installs Python 3.12 and ffmpeg with winget when missing
  - Creates .venv and installs the Python packages
  - Installs / signs in the Claude CLI
  - Optional: -WithSeparation (Demucs, keeps background sound), -WithWhisper (videos without captions)

  Usage:  powershell -ExecutionPolicy Bypass -File setup.ps1 -WithSeparation
#>
param(
    [switch]$WithSeparation,
    [switch]$WithWhisper,
    [switch]$NoShortcut
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $Root

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Has-Winget { [bool](Get-Command winget -ErrorAction SilentlyContinue) }

if ($Root.Length -gt 80) {
    Write-Host "Luu y: duong dan thu muc kha dai ($($Root.Length) ky tu). Neu pip bao loi, hay clone vao thu muc ngan hon, vd C:\tools\transv" -ForegroundColor Yellow
}

# ---------------------------------------------------------------- Python
Step "Kiem tra Python (>= 3.10)"
function Find-Python {
    $cands = @()
    if (Get-Command py -ErrorAction SilentlyContinue) { $cands += ,@("py", "-3") }
    $cands += ,@("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe")
    $cands += ,@("python")
    foreach ($c in $cands) {
        try {
            $exe = $c[0]; $extra = @($c | Select-Object -Skip 1)
            $v = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v -and ([version]$v -ge [version]"3.10")) { return ,$c }
        } catch { }
    }
    return $null
}
$py = Find-Python
if (-not $py) {
    if (-not (Has-Winget)) { throw "Khong tim thay Python va winget. Cai Python 3.12 tu https://www.python.org roi chay lai." }
    winget install --id Python.Python.3.12 -e --scope user --silent --accept-source-agreements --accept-package-agreements
    Refresh-Path
    $py = Find-Python
    if (-not $py) { throw "Cai Python xong nhung chua tim thay. Mo terminal moi va chay lai setup.ps1." }
}
Write-Host "Python: $($py -join ' ')"

# ---------------------------------------------------------------- ffmpeg
Step "Kiem tra ffmpeg"
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    if (Has-Winget) {
        winget install --id Gyan.FFmpeg -e --silent --accept-source-agreements --accept-package-agreements
        Refresh-Path
    } else {
        Write-Host "Khong co winget: hay tu cai ffmpeg (https://ffmpeg.org) de dung che do tach giong." -ForegroundColor Yellow
    }
} else { Write-Host "ffmpeg: co" }

# ---------------------------------------------------------------- venv
Step "Tao moi truong Python (.venv) va cai thu vien"
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    $exe = $py[0]; $extra = @($py | Select-Object -Skip 1)
    & $exe @extra -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Khong tao duoc .venv" }
}
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r requirements.txt --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install that bai" }

Step "Tai giong doc offline tieng Viet (63 MB)"
& $venvPy -m transv.offline_tts
if ($LASTEXITCODE -ne 0) { Write-Host "Chua tai duoc giong offline. App se tu tai khi can." -ForegroundColor Yellow }

if ($WithSeparation) {
    Step "Cai Demucs (tach giong nguoi, giu am thanh nen) - tai khoang 1 GB"
    & $venvPy -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu --quiet
    & $venvPy -m pip install demucs --quiet
    if ($LASTEXITCODE -ne 0) { throw "Cai Demucs that bai" }
}
if ($WithWhisper) {
    Step "Cai faster-whisper (nhan dang giong noi cho video khong co phu de)"
    & $venvPy -m pip install faster-whisper --quiet
}

# ---------------------------------------------------------------- Claude CLI
Step "Kiem tra Claude CLI"
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
    Write-Host "Chua co Claude CLI, dang cai..."
    if (Get-Command npm -ErrorAction SilentlyContinue) {
        npm install -g @anthropic-ai/claude-code
    } else {
        Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
    }
    Refresh-Path
}
if (Get-Command claude -ErrorAction SilentlyContinue) {
    $status = $null
    try { $status = (claude auth status --json 2>$null | Out-String) | ConvertFrom-Json } catch { }
    if (-not $status -or -not $status.loggedIn) {
        Write-Host "Claude CLI chua dang nhap. Trinh duyet se mo de ban dang nhap tai khoan Claude." -ForegroundColor Yellow
        claude auth login
    } else {
        Write-Host "Claude CLI da dang nhap ($($status.authMethod))."
    }
} else {
    Write-Host "Khong cai duoc Claude CLI. Xem https://docs.claude.com/en/docs/claude-code/setup . Van dung duoc Google Translate." -ForegroundColor Yellow
}

# ---------------------------------------------------------------- Shortcut
if (-not $NoShortcut) {
    Step "Tao shortcut TransV tren Desktop"
    $desktop = [Environment]::GetFolderPath("Desktop")
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut((Join-Path $desktop "TransV.lnk"))
    $lnk.TargetPath = Join-Path $Root "start.bat"
    $lnk.WorkingDirectory = $Root
    $lnk.Save()
}

Write-Host "`nXong! Chay start.bat (hoac shortcut TransV tren Desktop) de mo app." -ForegroundColor Green
