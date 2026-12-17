<#
.SYNOPSIS
    安裝或更新 Antigravity 本機 Plugin (google-ai-router) 至使用者組態目錄。
.DESCRIPTION
    將 plugin_bundle 內的 plugin.json、mcp_config.json 與 assets\logo.svg
    安全複製至 C:\Users\USER\.gemini\config\plugins\google-ai-router\，
    並驗證 JSON 語法、零硬編碼 API 金鑰與 SVG 資產完整性。
    相容 Windows PowerShell 5.1。
#>
[CmdletBinding()]
param(
    [string]$TargetRoot = (Join-Path $env:USERPROFILE ".gemini\config\plugins\google-ai-router")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$BundleRoot  = Join-Path $ProjectRoot "plugin_bundle"

Write-Host "=== Google AI 資源中心 Plugin 安裝與驗證 ===" -ForegroundColor Cyan
Write-Host "來源套件: $BundleRoot"
Write-Host "安裝目標: $TargetRoot"

if (-not (Test-Path -LiteralPath $BundleRoot)) {
    throw "找不到 plugin_bundle 目錄：$BundleRoot"
}

$RequiredFiles = @(
    "plugin.json",
    "mcp_config.json",
    "assets\logo.svg"
)

foreach ($relPath in $RequiredFiles) {
    $srcPath = Join-Path $BundleRoot $relPath
    if (-not (Test-Path -LiteralPath $srcPath)) {
        throw "缺少必要套件檔案：$srcPath"
    }
}

# 1. 安裝前驗證 JSON 語法與零機密外洩
$JsonFiles = @(
    (Join-Path $BundleRoot "plugin.json"),
    (Join-Path $BundleRoot "mcp_config.json"),
    (Join-Path $BundleRoot "examples\gemini_notebook_remote_mcp.json"),
    (Join-Path $BundleRoot "examples\claude_code_mcp.json")
)

foreach ($jf in $JsonFiles) {
    if (Test-Path -LiteralPath $jf) {
        $raw = Get-Content -LiteralPath $jf -Raw -Encoding UTF8
        if ($raw -match '(?:AIza|AQ\.)[0-9A-Za-z_\-]{20,}') {
            throw "安全攔截：偵測到硬編碼 Google API Key 於 $jf，中止安裝！"
        }
        try {
            $parsed = $raw | ConvertFrom-Json
            if ($null -eq $parsed) {
                throw "JSON 解析結果為空"
            }
        } catch {
            throw "JSON 語法無效 ($jf)：$($_.Exception.Message)"
        }
    }
}

# 2. 建立目標目錄並乾淨複製必要檔案
$TargetAssets = Join-Path $TargetRoot "assets"
New-Item -ItemType Directory -Path $TargetAssets -Force | Out-Null

foreach ($relPath in $RequiredFiles) {
    $srcPath = Join-Path $BundleRoot $relPath
    $dstPath = Join-Path $TargetRoot $relPath
    $dstDir  = Split-Path -Parent $dstPath
    if (-not (Test-Path -LiteralPath $dstDir)) {
        New-Item -ItemType Directory -Path $dstDir -Force | Out-Null
    }
    Copy-Item -LiteralPath $srcPath -Destination $dstPath -Force
}

# Dynamically patch installed mcp_config.json with this machine's uv path & ProjectRoot
$InstalledMcpPath = Join-Path $TargetRoot "mcp_config.json"
$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
$uvExe = if ($uvCmd) { $uvCmd.Source } else {
    $fallbackUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (Test-Path -LiteralPath $fallbackUv) { $fallbackUv } else { "uv" }
}
$parentWs = Split-Path -Parent $ProjectRoot
$workspaceRoot = if ($env:GOOGLE_AI_ROUTER_WORKSPACE_ROOT) { $env:GOOGLE_AI_ROUTER_WORKSPACE_ROOT } elseif ($parentWs) { $parentWs } else { $ProjectRoot }
$mcpCfg = (Get-Content -LiteralPath $InstalledMcpPath -Raw -Encoding UTF8) | ConvertFrom-Json
$srv = $mcpCfg.mcpServers.'google-ai-router'
$srv.command = $uvExe
$srv.args = @("--directory", $ProjectRoot, "run", "python", "-m", "router_mcp.server")
if ($null -eq $srv.env) {
    $srv | Add-Member -NotePropertyName "env" -NotePropertyValue ([pscustomobject]@{})
}
$srv.env | Add-Member -NotePropertyName "GOOGLE_AI_ROUTER_WORKSPACE_ROOT" -NotePropertyValue $workspaceRoot -Force
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($InstalledMcpPath, (($mcpCfg | ConvertTo-Json -Depth 8) + "`n"), $utf8NoBom)

foreach ($optDir in @("rules", "skills")) {
    $srcDir = Join-Path $BundleRoot $optDir
    if (Test-Path -LiteralPath $srcDir) {
        $dstDir = Join-Path $TargetRoot $optDir
        if (Test-Path -LiteralPath $dstDir) {
            Remove-Item -LiteralPath $dstDir -Recurse -Force
        }
        Copy-Item -LiteralPath $srcDir -Destination $dstDir -Recurse -Force
    }
}

# 3. 安裝後驗證目標檔案
$InstalledPluginJson = Join-Path $TargetRoot "plugin.json"
$InstalledMcpJson    = Join-Path $TargetRoot "mcp_config.json"
$InstalledLogo       = Join-Path $TargetRoot "assets\logo.svg"

$pluginObj = (Get-Content -LiteralPath $InstalledPluginJson -Raw -Encoding UTF8) | ConvertFrom-Json
$mcpObj    = (Get-Content -LiteralPath $InstalledMcpJson -Raw -Encoding UTF8) | ConvertFrom-Json
$logoInfo  = Get-Item -LiteralPath $InstalledLogo

if ($pluginObj.name -ne "google-ai-router") {
    throw "plugin.json 的 name 欄位異常：$($pluginObj.name)"
}
if ($null -eq $mcpObj.mcpServers -or $null -eq $mcpObj.mcpServers.'google-ai-router') {
    throw "mcp_config.json 缺少 google-ai-router 伺服器定義"
}
if ($logoInfo.Length -le 0) {
    throw "assets\logo.svg 檔案大小為 0"
}

Write-Host "[OK] plugin.json 驗證通過 (name=$($pluginObj.name), version=$($pluginObj.version))" -ForegroundColor Green
Write-Host "[OK] mcp_config.json 驗證通過 (command=$($mcpObj.mcpServers.'google-ai-router'.command), 零硬編碼金鑰)" -ForegroundColor Green
Write-Host "[OK] assets\logo.svg 驗證通過 ($($logoInfo.Length) bytes)" -ForegroundColor Green
Write-Host ""
Write-Host "Plugin 已成功安裝至：$TargetRoot" -ForegroundColor Cyan
Write-Host "提示：Antigravity 會自動探索本機 Plugin；若左側 Sidebar 尚未顯示「Google AI 資源中心」，請重新整理或重啟 Antigravity Desktop App，或在 MCP Servers 重新載入 google-ai-router。" -ForegroundColor Yellow