<#
.SYNOPSIS
    Strictly read-only local compliance, budget, plugin, and secret-leak audit script.
.DESCRIPTION
    Audits the Google AI Resource Orchestrator installation without modifying any files
    and WITHOUT ever printing any API key (AIza...) or 64-hex token:
      1. api_keys.env existence, key presence (redacted), and owner-only Windows ACL.
      2. budget_config.json Stage 1 (<= NT$2,400 / NT$50) & Stage 2 (<= NT$300 / NT$30) caps.
      3. Installed Antigravity plugin JSONs & SVG icon under ~/.gemini/config/plugins/google-ai-router/.
      4. Verification that stale gembridge / cloudflared tunnel processes are stopped.
      5. Exclusion of GeminiDock / GemLatch UI automation tools.
      6. Repo-wide zero-secret scan (no AIza keys, no 64-hex tokens, no .env/.db inside repo)
         and zero deprecated Gemini model IDs in router_mcp/*.py.
    Compatible with Windows PowerShell 5.1.
#>
[CmdletBinding()]
param(
    [string]$ProjectDir = "",
    [string]$SkillDir = "d:\AgyPlace\.agents\skills\google-ai-resource-orchestrator",
    [string]$StateDir = (Join-Path $env:USERPROFILE ".local-agent-gateway"),
    [string]$PluginDir = (Join-Path $env:USERPROFILE ".gemini\config\plugins\google-ai-router")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Continue"

if ([string]::IsNullOrWhiteSpace($ProjectDir)) {
    $ProjectDir = Split-Path -Parent $PSScriptRoot
}

$script:PassCount = 0
$script:WarnCount = 0
$script:FailCount = 0

function Write-Check {
    param(
        [Parameter(Mandatory = $true)][ValidateSet("PASS", "WARN", "FAIL")][string]$Status,
        [Parameter(Mandatory = $true)][string]$Category,
        [Parameter(Mandatory = $true)][string]$Detail
    )
    switch ($Status) {
        "PASS" {
            $script:PassCount++
            Write-Host ("[PASS] [{0}] {1}" -f $Category, $Detail) -ForegroundColor Green
        }
        "WARN" {
            $script:WarnCount++
            Write-Host ("[WARN] [{0}] {1}" -f $Category, $Detail) -ForegroundColor Yellow
        }
        "FAIL" {
            $script:FailCount++
            Write-Host ("[FAIL] [{0}] {1}" -f $Category, $Detail) -ForegroundColor Red
        }
    }
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " Google AI Resource Orchestrator — 唯讀合規與資安稽核" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "稽核時間：$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))"
Write-Host "專案目錄：$ProjectDir"
Write-Host "狀態目錄：$StateDir"
Write-Host "外掛目錄：$PluginDir"
Write-Host ""

# ------------------------------------------------------------------
# 1. api_keys.env & Owner-Only ACL Audit (NEVER prints key values!)
# ------------------------------------------------------------------
$apiKeysFile = Join-Path $StateDir "api_keys.env"
if (Test-Path -LiteralPath $apiKeysFile) {
    $lines = Get-Content -LiteralPath $apiKeysFile -Encoding UTF8
    $hasPaid = $false
    $paidLen = 0
    foreach ($raw in $lines) {
        $line = $raw.Trim()
        if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith("#")) { continue }
        $idx = $line.IndexOf("=")
        if ($idx -lt 1) { continue }
        $k = $line.Substring(0, $idx).Trim()
        $v = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
        if ($k -eq "GEMINI_API_KEY_PAID" -and -not [string]::IsNullOrWhiteSpace($v)) {
            $hasPaid = $true
            $paidLen = $v.Length
        }
    }
    if ($hasPaid) {
        Write-Check -Status "PASS" -Category "API_KEYS" -Detail ("api_keys.env 已設定 GEMINI_API_KEY_PAID（長度={0}, [REDACTED]）" -f $paidLen)
    } else {
        Write-Check -Status "WARN" -Category "API_KEYS" -Detail "api_keys.env 存在但缺少 GEMINI_API_KEY_PAID（請執行 scripts\setup_api_keys.ps1）"
    }

    $aclLines = & icacls $apiKeysFile 2>&1
    $aclExit = $LASTEXITCODE
    $aclText = ($aclLines | Out-String)
    $hasBroad = ($aclText -match '(?im)(Everyone|BUILTIN\\Users|Authenticated Users|\\Users:|NT AUTHORITY\\Authenticated Users)')
    $hasUser = ($aclText -match [regex]::Escape($env:USERNAME))
    if ($aclExit -eq 0 -and (-not $hasBroad) -and $hasUser) {
        Write-Check -Status "PASS" -Category "ACL" -Detail "api_keys.env Windows ACL 僅限擁有者／SYSTEM，無 Everyone/Users 存取"
    } else {
        Write-Check -Status "FAIL" -Category "ACL" -Detail "api_keys.env 權限過寬或 icacls 異常，請重新執行 scripts\setup_api_keys.ps1 硬化 ACL"
    }
} else {
    Write-Check -Status "WARN" -Category "API_KEYS" -Detail "尚未建立 api_keys.env（首次使用前請執行 scripts\setup_api_keys.ps1 寫入 K1 Key）"
}

# ------------------------------------------------------------------
# 2. budget_config.json Caps Audit
# ------------------------------------------------------------------
$budgetFile = Join-Path $StateDir "budget_config.json"
if (Test-Path -LiteralPath $budgetFile) {
    try {
        $cfg = Get-Content -LiteralPath $budgetFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $s1 = $cfg.stages.stage1_credits_burn_down
        $s2 = $cfg.stages.stage2_monthly_free_grant
        $s1Ok = ($null -ne $s1) -and ([double]$s1.total_cap_twd -le 2400.0) -and ([double]$s1.per_call_cap_twd -le 50.0)
        $s2Ok = ($null -ne $s2) -and ([double]$s2.monthly_cap_twd -le 300.0) -and ([double]$s2.per_call_cap_twd -le 30.0)
        if ($s1Ok -and $s2Ok) {
            Write-Check -Status "PASS" -Category "BUDGET" -Detail ("budget_config.json 合規（active={0}, Stage1<={1}/{2}, Stage2<={3}/{4}）" -f $cfg.active_stage, $s1.total_cap_twd, $s1.per_call_cap_twd, $s2.monthly_cap_twd, $s2.per_call_cap_twd)
        } else {
            Write-Check -Status "FAIL" -Category "BUDGET" -Detail "budget_config.json 預算上限超過安全紅線（Stage1 須<=2400/50, Stage2 須<=300/30）"
        }
    } catch {
        Write-Check -Status "FAIL" -Category "BUDGET" -Detail ("budget_config.json JSON 解析失敗：{0}" -f $_.Exception.Message)
    }
} else {
    Write-Check -Status "PASS" -Category "BUDGET" -Detail "budget_config.json 尚未初始化（將於 MCP 首次啟動時自動建立 Stage1<=2400 / Stage2<=300 安全預設值）"
}

# ------------------------------------------------------------------
# 3. Installed Antigravity Plugin Audit
# ------------------------------------------------------------------
$pluginJsonPath = Join-Path $PluginDir "plugin.json"
$pluginMcpPath = Join-Path $PluginDir "mcp_config.json"
$pluginLogoPath = Join-Path $PluginDir "assets\logo.svg"

if (Test-Path -LiteralPath $pluginJsonPath) {
    try {
        $pj = Get-Content -LiteralPath $pluginJsonPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($pj.name -eq "google-ai-router") {
            Write-Check -Status "PASS" -Category "PLUGIN" -Detail ("plugin.json 有效（name={0}, version={1}）" -f $pj.name, $pj.version)
        } else {
            Write-Check -Status "FAIL" -Category "PLUGIN" -Detail ("plugin.json name 不符預期：{0}" -f $pj.name)
        }
    } catch {
        Write-Check -Status "FAIL" -Category "PLUGIN" -Detail ("plugin.json JSON 解析失敗：{0}" -f $_.Exception.Message)
    }
} else {
    Write-Check -Status "FAIL" -Category "PLUGIN" -Detail "找不到已安裝之 plugin.json（請執行 scripts\install_plugin.ps1）"
}

if (Test-Path -LiteralPath $pluginMcpPath) {
    try {
        $rawMcp = Get-Content -LiteralPath $pluginMcpPath -Raw -Encoding UTF8
        $null = $rawMcp | ConvertFrom-Json
        $hasKeyLeak = ($rawMcp -match 'AIza[0-9A-Za-z_-]{20,}')
        if (-not $hasKeyLeak) {
            Write-Check -Status "PASS" -Category "PLUGIN" -Detail "mcp_config.json 為有效 JSON 且無硬編碼 API Key"
        } else {
            Write-Check -Status "FAIL" -Category "PLUGIN" -Detail "mcp_config.json 疑似包含硬編碼 API Key！"
        }
    } catch {
        Write-Check -Status "FAIL" -Category "PLUGIN" -Detail ("mcp_config.json JSON 解析失敗：{0}" -f $_.Exception.Message)
    }
} else {
    Write-Check -Status "FAIL" -Category "PLUGIN" -Detail "找不到已安裝之 mcp_config.json（請執行 scripts\install_plugin.ps1）"
}

if (Test-Path -LiteralPath $pluginLogoPath) {
    Write-Check -Status "PASS" -Category "PLUGIN" -Detail "assets\logo.svg 存在"
} else {
    Write-Check -Status "FAIL" -Category "PLUGIN" -Detail "缺少已安裝之 assets\logo.svg"
}

# ------------------------------------------------------------------
# 4. Stale GemBridge / Cloudflared Tunnel & Exclusion Audit
# ------------------------------------------------------------------
$staleTunnelProcs = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessName -match '^(cloudflared|gembridge)$'
})
if ($staleTunnelProcs.Count -eq 0) {
    Write-Check -Status "PASS" -Category "TUNNEL" -Detail "確認無殘留之 gembridge 或 cloudflared 公網隧道進程"
} else {
    $names = ($staleTunnelProcs | ForEach-Object { "{0}(PID:{1})" -f $_.ProcessName, $_.Id }) -join ", "
    Write-Check -Status "FAIL" -Category "TUNNEL" -Detail ("偵測到仍在執行的隧道進程：{0}，請執行 gembridge stop" -f $names)
}

$geminiDockCmd = Get-Command "geminidock" -ErrorAction SilentlyContinue
$gemLatchCmd = Get-Command "gemlatch" -ErrorAction SilentlyContinue
if ($null -eq $geminiDockCmd -and $null -eq $gemLatchCmd) {
    Write-Check -Status "PASS" -Category "EXCLUSION" -Detail "確認未安裝 GeminiDock 或 GemLatch（零封號風險）"
} else {
    Write-Check -Status "FAIL" -Category "EXCLUSION" -Detail "偵測到違規 UI 自動化工具（GeminiDock / GemLatch）！"
}

# ------------------------------------------------------------------
# 5. Repo Zero-Secret & Zero-Deprecated-Model Scan
# ------------------------------------------------------------------
$secretHits = @()
$forbiddenFiles = @()
$deprecatedHits = @()

$scanRoots = @($ProjectDir, $SkillDir) | Where-Object { Test-Path -LiteralPath $_ }
foreach ($root in $scanRoots) {
    $files = Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue | Where-Object {
        $_.FullName -notmatch '\\(\.venv|node_modules|__pycache__|\.pytest_cache|_handoff_packs|\.git)\\'
    }
    foreach ($f in $files) {
        if ($f.Name -match '(?i)(\.env$|^api_keys\.env$|^gateway\.env$|\.db$|\.db-wal$|\.db-shm$)') {
            $forbiddenFiles += $f.FullName
            continue
        }
        if ($f.Length -gt 5MB) { continue }
        try {
            $txt = Get-Content -LiteralPath $f.FullName -Raw -Encoding UTF8 -ErrorAction SilentlyContinue
            if ([string]::IsNullOrEmpty($txt)) { continue }
            if ($txt -match 'AIza[0-9A-Za-z_-]{35}') {
                $secretHits += ($f.FullName + " (AIza pattern)")
            }
            if ($txt -match '(?i)(TASK_GATEWAY_TOKEN|GEMINI_API_KEY_PAID)\s*=\s*[0-9A-Za-z_-]{32,}') {
                $secretHits += ($f.FullName + " (key assignment)")
            }
            if ($f.Extension -eq ".py" -and $f.FullName -match '\\router_mcp\\') {
                if ($txt -match '(?i)(["'']gemini-(?:2\.5|2\.0|1\.5|1\.0)-|import\s+google\.generativeai|from\s+google\s+import\s+generativeai|google-generativeai)') {
                    $deprecatedHits += $f.FullName
                }
            }
        } catch {
            # Ignore unreadable binary files
        }
    }
}

if ($forbiddenFiles.Count -eq 0) {
    Write-Check -Status "PASS" -Category "REPO_HYGIENE" -Detail "專案與 Skill 目錄內無 .env 或 .db 機密檔案"
} else {
    Write-Check -Status "FAIL" -Category "REPO_HYGIENE" -Detail ("發現不應存在於倉庫內的敏感檔：{0}" -f ($forbiddenFiles -join ", "))
}

if ($secretHits.Count -eq 0) {
    Write-Check -Status "PASS" -Category "SECRETS" -Detail "全專案與 Skill 掃描：0 筆 AIza 金鑰或敏感賦值洩漏"
} else {
    Write-Check -Status "FAIL" -Category "SECRETS" -Detail ("偵測到疑似機密洩漏：{0}" -f ($secretHits -join ", "))
}

if ($deprecatedHits.Count -eq 0) {
    Write-Check -Status "PASS" -Category "MODELS" -Detail "router_mcp/*.py 掃描：0 筆已淘汰模型或舊版 SDK 參照"
} else {
    Write-Check -Status "FAIL" -Category "MODELS" -Detail ("router_mcp/*.py 發現已淘汰模型或舊 SDK：{0}" -f ($deprecatedHits -join ", "))
}

# ------------------------------------------------------------------
# 6. Core Documentation & Skill Presence Check
# ------------------------------------------------------------------
$requiredDocs = @(
    (Join-Path $ProjectDir ".gitignore"),
    (Join-Path $ProjectDir "README.md"),
    (Join-Path $ProjectDir "handoff.md"),
    (Join-Path $SkillDir "SKILL.md"),
    (Join-Path $SkillDir "references\resource_matrix_14.md"),
    (Join-Path $SkillDir "references\legal_paper_rag_sop.md")
)
$missingDocs = @($requiredDocs | Where-Object { -not (Test-Path -LiteralPath $_) })
if ($missingDocs.Count -eq 0) {
    Write-Check -Status "PASS" -Category "DOCS" -Detail "核心文件（.gitignore / README / handoff / Master Skill & References）全數齊備"
} else {
    Write-Check -Status "FAIL" -Category "DOCS" -Detail ("缺少必要文件：{0}" -f ($missingDocs -join ", "))
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ("稽核總結：PASS = {0} / WARN = {1} / FAIL = {2}" -f $script:PassCount, $script:WarnCount, $script:FailCount) -ForegroundColor $(if ($script:FailCount -eq 0) { "Green" } else { "Red" })
Write-Host "============================================================" -ForegroundColor Cyan

if ($script:FailCount -gt 0) {
    exit 1
}
exit 0
