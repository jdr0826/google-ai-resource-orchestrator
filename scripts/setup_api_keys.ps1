<#
.SYNOPSIS
    Securely configure Google AI API keys in C:\Users\USER\.local-agent-gateway\api_keys.env.
.DESCRIPTION
    Prompts interactively using Read-Host -AsSecureString (never echoes or prints any key!),
    writes GEMINI_API_KEY_PAID (recommends K1: dedicated key 'agy-router-paid' under project
    'your-gemini-paid') and optional GEMINI_API_KEY_FREE to api_keys.env, and enforces strict
    owner-only Windows ACLs via icacls (NT AUTHORITY\SYSTEM + current user SID only, inheritance
    removed). Compatible with Windows PowerShell 5.1.
#>
[CmdletBinding()]
param(
    [string]$EnvDir = (Join-Path $env:USERPROFILE ".local-agent-gateway"),
    [string]$EnvFileName = "api_keys.env"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function ConvertFrom-SecureStringPlain {
    param([System.Security.SecureString]$SecureValue)
    if ($null -eq $SecureValue -or $SecureValue.Length -eq 0) {
        return ""
    }
    $bstr = [System.IntPtr]::Zero
    try {
        $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($SecureValue)
        return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        if ($bstr -ne [System.IntPtr]::Zero) {
            [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        }
    }
}

function Read-ExistingEnvMap {
    param([string]$Path)
    $map = [ordered]@{}
    if (-not (Test-Path -LiteralPath $Path)) {
        return $map
    }
    $lines = Get-Content -LiteralPath $Path -Encoding UTF8
    foreach ($raw in $lines) {
        $line = $raw.Trim()
        if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim()
        if (($v.StartsWith('"') -and $v.EndsWith('"')) -or ($v.StartsWith("'") -and $v.EndsWith("'"))) {
            if ($v.Length -ge 2) { $v = $v.Substring(1, $v.Length - 2) }
        }
        $map[$k] = $v
    }
    return $map
}

function Set-OwnerOnlyAcl {
    param([Parameter(Mandatory = $true)][string]$TargetPath)
    $currentSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $grantSystem = "*S-1-5-18:(F)"
    $grantUser = "*$currentSid`:(F)"

    & icacls $TargetPath /inheritance:r /grant:r $grantSystem /grant:r $grantUser | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "icacls failed with exit code $LASTEXITCODE on $TargetPath"
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Google AI Resource Orchestrator — 安全 API Key 設定工具" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "[策略建議 K1]" -ForegroundColor Yellow
Write-Host "  1. 請在 Google AI Studio 的同一個專案 (your-gemini-paid) 內建立第 2 把獨立 Key，"
Write-Host "     建議命名為 'agy-router-paid'（與 Claude Code 共用同一筆 NT`$2.7K 抵免額與"
Write-Host "     Project Spend Cap，但後台可按 Key 清楚分帳、且單邊輪換不斷線）。"
Write-Host "  2. 絕不要將 API Key 貼入 Antigravity Desktop App 的 BYOK 設定，以免覆蓋 Pro 額度！"
Write-Host "  3. 輸入過程將完全隱碼，且本腳本絕不會在終端機印出任何金鑰字元。"
Write-Host ""

if (-not (Test-Path -LiteralPath $EnvDir)) {
    New-Item -ItemType Directory -Path $EnvDir -Force | Out-Null
}
$envPath = Join-Path $EnvDir $EnvFileName
$existing = Read-ExistingEnvMap -Path $envPath

$hasExistingPaid = $existing.Contains("GEMINI_API_KEY_PAID") -and -not [string]::IsNullOrWhiteSpace($existing["GEMINI_API_KEY_PAID"])
$hasExistingFree = $existing.Contains("GEMINI_API_KEY_FREE") -and -not [string]::IsNullOrWhiteSpace($existing["GEMINI_API_KEY_FREE"])

if ($hasExistingPaid) {
    Write-Host "偵測到現有 GEMINI_API_KEY_PAID（已設定，[REDACTED]）。直接按 Enter 可保留原值。" -ForegroundColor DarkGray
}
$secPaid = Read-Host -Prompt "請輸入 GEMINI_API_KEY_PAID（推薦 K1: agy-router-paid）" -AsSecureString
$paidVal = (ConvertFrom-SecureStringPlain -SecureValue $secPaid).Trim()

if ([string]::IsNullOrWhiteSpace($paidVal)) {
    if ($hasExistingPaid) {
        $paidVal = $existing["GEMINI_API_KEY_PAID"]
        Write-Host "保留現有 GEMINI_API_KEY_PAID（[REDACTED]）。" -ForegroundColor Green
    } else {
        Write-Host "[錯誤] 未輸入 GEMINI_API_KEY_PAID，且目前無既有金鑰。已取消寫入。" -ForegroundColor Red
        exit 1
    }
} elseif ($paidVal -notmatch '^(?:AIza|AQ\.)[0-9A-Za-z_-]{20,}$') {
    Write-Host "[警告] 輸入的 GEMINI_API_KEY_PAID 格式不符常見 Google API Key 前綴（AIza / AQ.），請稍後以實測確認。" -ForegroundColor Yellow
}

if ($hasExistingFree) {
    Write-Host "偵測到現有 GEMINI_API_KEY_FREE（已設定，[REDACTED]）。直接按 Enter 可保留原值。" -ForegroundColor DarkGray
}
$secFree = Read-Host -Prompt "請輸入選用 GEMINI_API_KEY_FREE（可留空直接按 Enter 略過）" -AsSecureString
$freeVal = (ConvertFrom-SecureStringPlain -SecureValue $secFree).Trim()
if ([string]::IsNullOrWhiteSpace($freeVal) -and $hasExistingFree) {
    $freeVal = $existing["GEMINI_API_KEY_FREE"]
}

$outputLines = @(
    "# Google AI Resource Orchestrator local API keys (NEVER commit to Git!)"
    "# Managed by scripts/setup_api_keys.ps1 with owner-only Windows ACL."
    ("GEMINI_API_KEY_PAID={0}" -f $paidVal)
)
if (-not [string]::IsNullOrWhiteSpace($freeVal)) {
    $outputLines += ("GEMINI_API_KEY_FREE={0}" -f $freeVal)
}

# Write UTF-8 without BOM so Python dotenv / env parsers read cleanly
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$content = ($outputLines -join "`r`n") + "`r`n"
[System.IO.File]::WriteAllText($envPath, $content, $utf8NoBom)

# Enforce owner-only ACL (SYSTEM + current user SID, no inheritance)
Set-OwnerOnlyAcl -TargetPath $envPath

# Clear plaintext variables from memory immediately
$paidLen = $paidVal.Length
$freeLen = $freeVal.Length
$paidVal = $null
$freeVal = $null
$content = $null
$outputLines = $null

Write-Host ""
Write-Host "[完成] 已安全寫入：$envPath" -ForegroundColor Green
Write-Host ("  - GEMINI_API_KEY_PAID : 已設定（長度={0}, 數值=[REDACTED]）" -f $paidLen) -ForegroundColor Green
if ($freeLen -gt 0) {
    Write-Host ("  - GEMINI_API_KEY_FREE : 已設定（長度={0}, 數值=[REDACTED]）" -f $freeLen) -ForegroundColor Green
} else {
    Write-Host "  - GEMINI_API_KEY_FREE : 未設定（選用）" -ForegroundColor DarkGray
}
Write-Host "  - Windows ACL         : 已套用僅限 SYSTEM 與目前使用者 SID 之專屬存取權限。" -ForegroundColor Green
Write-Host ""
Write-Host "下一步建議執行唯讀資安稽核：" -ForegroundColor Cyan
Write-Host '  & "d:\AgyPlace\115-12-17 Google-AI-Resource-Orchestrator\scripts\audit_router.ps1"'
exit 0
