<#
.SYNOPSIS
    Launch an isolated agy CLI session using GEMINI_API_KEY_PAID from api_keys.env.
.DESCRIPTION
    Safely loads GEMINI_API_KEY_PAID from C:\Users\USER\.local-agent-gateway\api_keys.env
    into process-scoped environment variables ONLY (never prints the key, never modifies
    User/Machine environment variables, and NEVER touches Antigravity Desktop App settings
    so your free Google AI Pro quota stays intact). Restores prior env state on exit.
    Compatible with Windows PowerShell 5.1.
#>
[CmdletBinding()]
param(
    [string]$EnvFile = (Join-Path $env:USERPROFILE ".local-agent-gateway\api_keys.env"),
    [string]$BudgetFile = (Join-Path $env:USERPROFILE ".local-agent-gateway\budget_config.json"),
    [string[]]$AgyArgs = @(),
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-AgyPath {
    $direct = Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"
    if (Test-Path -LiteralPath $direct) {
        return $direct
    }
    $cmd = Get-Command "agy.exe" -ErrorAction SilentlyContinue
    if ($null -ne $cmd) {
        return $cmd.Source
    }
    return $null
}

function Read-PaidApiKey {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return ""
    }
    $lines = Get-Content -LiteralPath $Path -Encoding UTF8
    foreach ($raw in $lines) {
        $line = $raw.Trim()
        if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $k = $line.Substring(0, $idx).Trim()
        if ($k -eq "GEMINI_API_KEY_PAID") {
            $v = $line.Substring($idx + 1).Trim()
            if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
                if ($v.Length -ge 2) { $v = $v.Substring(1, $v.Length - 2) }
            }
            return $v
        }
    }
    return ""
}

Write-Host "============================================================" -ForegroundColor Yellow
Write-Host " [重要警告] Antigravity CLI 單次隔離 BYOK 模式" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Yellow
Write-Host "  - 請僅在 Antigravity Google AI Pro 額度暫時歸零時使用本備援腳本。"
Write-Host "  - 本腳本僅將金鑰注入「本次 CLI 行程」，結束後立即還原清除，絕不影響桌面版 App！"
Write-Host "  - 切勿手動將 API Key 貼入 Antigravity Desktop App Settings。"
Write-Host ""

if (Test-Path -LiteralPath $BudgetFile) {
    try {
        $b = Get-Content -LiteralPath $BudgetFile -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-Host ("目前本機預算階段：{0}（外部校正偏移：NT${1}）" -f $b.active_stage, $b.external_spend_offset_twd) -ForegroundColor Cyan
    } catch {
        Write-Host "[提示] 無法解析 budget_config.json，請稍後執行 audit_router.ps1 檢查。" -ForegroundColor Yellow
    }
}

$agyExe = Resolve-AgyPath
if ($null -eq $agyExe) {
    Write-Host "[錯誤] 找不到 agy.exe（預期路徑：$env:LOCALAPPDATA\agy\bin\agy.exe）。" -ForegroundColor Red
    exit 1
}

$paidKey = Read-PaidApiKey -Path $EnvFile
if ([string]::IsNullOrWhiteSpace($paidKey)) {
    Write-Host "[錯誤] 無法從 $EnvFile 讀取 GEMINI_API_KEY_PAID。" -ForegroundColor Red
    Write-Host '請先執行：& "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\scripts\setup_api_keys.ps1"' -ForegroundColor Yellow
    exit 1
}

$prevGeminiKey = $env:GEMINI_API_KEY
$prevGoogleKey = $env:GOOGLE_API_KEY
$hadGeminiKey = Test-Path Env:GEMINI_API_KEY
$hadGoogleKey = Test-Path Env:GOOGLE_API_KEY

$exitCode = 0
try {
    $env:GEMINI_API_KEY = $paidKey
    $env:GOOGLE_API_KEY = $paidKey
    $paidKey = $null

    Write-Host "[就緒] 已載入 GEMINI_API_KEY_PAID 至單次工作階段（[REDACTED]）。" -ForegroundColor Green
    Write-Host "執行檔：$agyExe" -ForegroundColor DarkGray

    if ($DryRun) {
        Write-Host "[DryRun] 驗證通過：未啟動 agy CLI，即將清除工作階段環境變數。" -ForegroundColor Cyan
        $exitCode = 0
    } else {
        if ($AgyArgs.Count -gt 0) {
            & $agyExe @AgyArgs
        } else {
            & $agyExe
        }
        $exitCode = $LASTEXITCODE
    }
} finally {
    $paidKey = $null
    if ($hadGeminiKey) {
        $env:GEMINI_API_KEY = $prevGeminiKey
    } else {
        Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
    }
    if ($hadGoogleKey) {
        $env:GOOGLE_API_KEY = $prevGoogleKey
    } else {
        Remove-Item Env:GOOGLE_API_KEY -ErrorAction SilentlyContinue
    }
    Write-Host "[清理完成] 已還原終端環境變數，Antigravity Desktop App Pro 額度未受影響。" -ForegroundColor Green
}

exit $exitCode
