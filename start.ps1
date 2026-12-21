<#
  Start TransV and open it in Brave (or the default browser if Brave is not installed).
  Usage: start.ps1 [-Port 8765] [-DefaultBrowser]
#>
param(
    [int]$Port = 8765,
    [switch]$DefaultBrowser
)
$Root = Split-Path -Parent $MyInvocation.MyCommand.Definition
Set-Location $Root
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")

$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Chua cai dat. Chay setup.bat truoc." -ForegroundColor Yellow
    exit 1
}

$url = "http://127.0.0.1:$Port/"
$brave = @(
    "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe",
    "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
    "${env:ProgramFiles(x86)}\BraveSoftware\Brave-Browser\Application\brave.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

$pyArgs = @("-m", "transv", "--port", $Port)
if ($brave -and -not $DefaultBrowser) {
    $pyArgs += "--no-browser"
    Start-Job -ScriptBlock { param($b, $u) Start-Sleep 2; Start-Process $b $u } -ArgumentList $brave, $url | Out-Null
}
& $venvPy @pyArgs
