<#
.SYNOPSIS
    Start the standalone local loopback Web Dashboard (127.0.0.1:8788/dashboard).
.DESCRIPTION
    Launches router_mcp.dashboard_app via uv strictly bound to 127.0.0.1.
    Any request carrying reverse-proxy or tunnel headers is rejected with HTTP 404.
    Compatible with Windows PowerShell 5.1.
#>
[CmdletBinding()]
param(
    [int]$Port = 8788,
    [switch]$OpenBrowser
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-UvPath {
    $cmd = Get-Command "uv" -ErrorAction SilentlyContinue
    if ($null -ne $cmd) {
        return $cmd.Source
    }
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\uv\uv.exe")
    )
    foreach ($p in $candidates) {
        if (Test-Path -LiteralPath $p) {
            return $p
        }
    }
    return $null
}

$projectDir = Split-Path -Parent $PSScriptRoot
$uvPath = Resolve-UvPath
if ($null -eq $uvPath) {
    Write-Host "[錯誤] 找不到 uv 執行檔，請先安裝 uv 或確認 PATH 包含 C:\Users\USER\.local\bin。" -ForegroundColor Red
    exit 1
}

if ($Port -lt 1024 -or $Port -gt 65535) {
    Write-Host "[錯誤] Port 必須介於 1024 至 65535 之間。" -ForegroundColor Red
    exit 1
}

$dashboardUrl = "http://127.0.0.1:$Port/dashboard"
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Google AI 資源中心 — 本機獨立儀表板 (Loopback Only)" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "專案目錄：$projectDir"
Write-Host "儀表板網址：$dashboardUrl" -ForegroundColor Green
Write-Host "安全聲明：僅綁定 127.0.0.1，帶代理／隧道標頭之請求一律回傳 HTTP 404。" -ForegroundColor DarkGray
Write-Host "按 Ctrl+C 即可停止本機儀表板伺服器。" -ForegroundColor DarkGray
Write-Host ""

$env:GOOGLE_AI_ROUTER_DASHBOARD_HOST = "127.0.0.1"
$env:GOOGLE_AI_ROUTER_DASHBOARD_PORT = [string]$Port

if ($OpenBrowser) {
    Start-Process $dashboardUrl
}

& $uvPath --directory $projectDir run python -m router_mcp.dashboard_app
exit $LASTEXITCODE
