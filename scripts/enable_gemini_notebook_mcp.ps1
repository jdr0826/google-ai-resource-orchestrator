<#
.SYNOPSIS
    1-click opt-in (or -Disable opt-out) for Google's official Gemini Notebook Remote MCP.
.DESCRIPTION
    Safely adds or removes:
        "gemini-notebook": { "url": "https://notebook.googleapis.com/mcp" }
    inside C:\Users\USER\.gemini\config\mcp_config.json, creating a timestamped .bak backup
    before modifying. Gracefully handles missing or 0-byte empty mcp_config.json files.
    Compatible with Windows PowerShell 5.1.
#>
[CmdletBinding()]
param(
    [switch]$Disable,
    [string]$ConfigPath = (Join-Path $env:USERPROFILE ".gemini\config\mcp_config.json"),
    [string]$EndpointUrl = "https://notebook.googleapis.com/mcp"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Convert-PsObjectToOrderedHash {
    param($InputObject)
    if ($null -eq $InputObject) { return $null }
    if ($InputObject -is [System.Collections.IDictionary]) {
        $ht = [ordered]@{}
        foreach ($k in $InputObject.Keys) {
            $ht[$k] = Convert-PsObjectToOrderedHash -InputObject $InputObject[$k]
        }
        return $ht
    }
    if ($InputObject -is [System.Management.Automation.PSCustomObject]) {
        $ht = [ordered]@{}
        foreach ($prop in $InputObject.PSObject.Properties) {
            $ht[$prop.Name] = Convert-PsObjectToOrderedHash -InputObject $prop.Value
        }
        return $ht
    }
    if (($InputObject -is [System.Collections.IEnumerable]) -and -not ($InputObject -is [string])) {
        $arr = @()
        foreach ($item in $InputObject) {
            $arr += ,(Convert-PsObjectToOrderedHash -InputObject $item)
        }
        return $arr
    }
    return $InputObject
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " 官方 Gemini Notebook Remote MCP 一鍵開關" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "目標設定檔：$ConfigPath"
Write-Host "官方端點  ：$EndpointUrl"
Write-Host ""

$configDir = Split-Path -Parent $ConfigPath
if (-not (Test-Path -LiteralPath $configDir)) {
    New-Item -ItemType Directory -Path $configDir -Force | Out-Null
}

$rootObj = [ordered]@{}
if (Test-Path -LiteralPath $ConfigPath) {
    $stamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
    $backupPath = "{0}.bak.{1}" -f $ConfigPath, $stamp
    Copy-Item -LiteralPath $ConfigPath -Destination $backupPath -Force
    Write-Host "[備份] 已建立備份檔：$backupPath" -ForegroundColor DarkGray

    $rawText = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8
    if (-not [string]::IsNullOrWhiteSpace($rawText)) {
        try {
            $parsed = $rawText | ConvertFrom-Json
            $converted = Convert-PsObjectToOrderedHash -InputObject $parsed
            if ($converted -is [System.Collections.IDictionary]) {
                $rootObj = $converted
            } else {
                throw "Root JSON must be an object."
            }
        } catch {
            Write-Host "[錯誤] 現有 mcp_config.json 解析失敗，已中止修改（原檔未動）：$($_.Exception.Message)" -ForegroundColor Red
            exit 1
        }
    }
}

if (-not $rootObj.Contains("mcpServers") -or -not ($rootObj["mcpServers"] -is [System.Collections.IDictionary])) {
    $rootObj["mcpServers"] = [ordered]@{}
}

$servers = $rootObj["mcpServers"]

if ($Disable) {
    if ($servers.Contains("gemini-notebook")) {
        $servers.Remove("gemini-notebook")
        Write-Host "[停用] 已從 mcpServers 移除 'gemini-notebook'。" -ForegroundColor Yellow
    } else {
        Write-Host "[略過] mcpServers 中原本即未設定 'gemini-notebook'。" -ForegroundColor DarkGray
    }
} else {
    $servers["gemini-notebook"] = [ordered]@{
        url = $EndpointUrl
    }
    Write-Host "[啟用] 已寫入官方 'gemini-notebook' Remote MCP 端點。" -ForegroundColor Green
}

$jsonOut = ($rootObj | ConvertTo-Json -Depth 12) + "`r`n"
# Validate JSON round-trip before writing
$null = $jsonOut | ConvertFrom-Json

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ConfigPath, $jsonOut, $utf8NoBom)

Write-Host "[完成] 已更新：$ConfigPath" -ForegroundColor Green
if (-not $Disable) {
    Write-Host ""
    Write-Host "後續步驟：" -ForegroundColor Cyan
    Write-Host "  1. 於 Antigravity 重新載入 MCP Servers。"
    Write-Host "  2. 透過官方 Google OAuth 彈窗登入個人帳號（Personal Preview 免費 500 本筆記本配額）。"
    Write-Host "  3. 嚴禁使用任何抽取瀏覽器 Cookie 的非官方 NotebookLM 套件。"
}
exit 0
