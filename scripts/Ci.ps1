# P10-09 统一 CI 检查入口。
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\Ci.ps1              # 默认门禁
#   powershell -ExecutionPolicy Bypass -File scripts\Ci.ps1 -Quick       # 只跑无数据库部分
#   powershell -ExecutionPolicy Bypass -File scripts\Ci.ps1 -WithBrowser # 附带浏览器层
#   powershell -ExecutionPolicy Bypass -File scripts\Ci.ps1 -RealModel   # 附带真实模型
#
# 门禁划分：
#   默认    后端 pytest（含真实 MySQL 集成，缺库即失败）+ 迁移幂等 + 前端类型与构建
#   -Quick  只跑不连数据库的单元测试（无 MySQL 也能验证逻辑）
#   显式    -WithBrowser 需要 5173/5174/8000 在运行（未运行则 skip，不算通过）
#           -RealModel 需要 REAL_MODEL_BASE_URL/REAL_MODEL_API_KEY（缺失则 skip，不算通过）
#
# 真实模型与浏览器测试**不进默认门禁**：发布验收仍须实际执行并把结果写进
# docs/acceptance-report.md，不能以「跳过」充当通过。
#
# 退出码：0 全部通过；1 有失败项；2 前置条件不满足（如默认门禁时 MySQL 不可用）。

param(
    [switch]$Quick,
    [switch]$WithBrowser,
    [switch]$RealModel
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$nodeDir = Join-Path $root '.tools\nodejs'
if (Test-Path $nodeDir) {
    $env:PATH = "$nodeDir;$env:PATH"
}

$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host "[前置] 缺少后端虚拟环境：$python" -ForegroundColor Red
    exit 2
}

$passed = @()
$failed = @()
$skipped = @()

function Invoke-Step {
    param(
        [string]$Name,
        [scriptblock]$Action
    )
    Write-Host ''
    Write-Host "==> $Name" -ForegroundColor Cyan
    & $Action
    if ($LASTEXITCODE -eq 0) {
        $script:passed += $Name
    } else {
        $script:failed += $Name
    }
}

# ---- 后端：数据库可达性（默认门禁要求真实 MySQL） -------------------------
if (-not $Quick) {
    Write-Host '==> 前置：应用数据库可达性' -ForegroundColor Cyan
    Push-Location $backend
    & $python -c "from app.infrastructure.db import get_engine; from sqlalchemy import text; c=get_engine().connect(); c.execute(text('SELECT 1')); c.close()"
    $dbCode = $LASTEXITCODE
    Pop-Location
    if ($dbCode -ne 0) {
        Write-Host '[前置] 应用数据库不可达，默认门禁无法执行（P10-09 要求真实 MySQL 集成）' -ForegroundColor Red
        Write-Host '       可用 -Quick 只跑无数据库部分，或先启动 MySQL（scripts\Start-Database.ps1）' -ForegroundColor Red
        exit 2
    }
}

# ---- 后端：pytest --------------------------------------------------------
if ($Quick) {
    Invoke-Step "backend pytest (not integration)" {
        Push-Location $backend
        & $python -m pytest -q -m 'not integration'
        Pop-Location
    }
} else {
    Invoke-Step "backend pytest (all, incl. MySQL integration)" {
        Push-Location $backend
        & $python -m pytest -q
        Pop-Location
    }
}

# ---- 后端：迁移幂等 ------------------------------------------------------
if (-not $Quick) {
    Invoke-Step "backend alembic upgrade head (idempotent)" {
        Push-Location $backend
        & (Join-Path $backend '.venv\Scripts\alembic.exe') upgrade head
        Pop-Location
    }
}

# ---- 前端：类型检查与构建 ------------------------------------------------
Invoke-Step "frontend typecheck (all workspaces)" { npm run typecheck }
Invoke-Step "frontend build (user-web + admin-web)" { npm run build }

# ---- 显式：浏览器层 ------------------------------------------------------
if ($WithBrowser) {
    Write-Host ''
    Write-Host '==> 显式任务：浏览器层（需 5173/5174/8000 在运行，未运行则跳过）' -ForegroundColor Cyan
    Push-Location $backend
    & $python -m pytest -q -m browser
    $browserCode = $LASTEXITCODE
    Pop-Location
    if ($browserCode -eq 0) {
        $passed += 'browser gate (explicit)'
    } elseif ($browserCode -eq 5) {
        # pytest 退出码 5 = 没有收集到用例；这里视为未执行
        $skipped += 'browser gate (no tests collected)'
    } else {
        $failed += 'browser gate (explicit)'
    }
}

# ---- 显式：真实模型 ------------------------------------------------------
if ($RealModel) {
    Write-Host ''
    Write-Host '==> 显式任务：真实模型（缺 Key 则跳过，不算通过）' -ForegroundColor Cyan
    Push-Location $backend
    $realText = & $python -m pytest -q -m real_model -rs 2>&1 | Out-String
    $realCode = $LASTEXITCODE
    Pop-Location
    Write-Host $realText
    if ($realCode -eq 0 -and $realText -match 'skipped') {
        # 缺凭据时 pytest 也是 0：必须按输出辨认，不能记成通过
        $skipped += 'real model task (credentials missing — NOT a pass)'
    } elseif ($realCode -eq 0) {
        $passed += 'real model task (explicit)'
    } elseif ($realCode -eq 5) {
        $skipped += 'real model task (no tests collected)'
    } else {
        $failed += 'real model task (explicit)'
    }
}

# ---- 汇总 ----------------------------------------------------------------
Write-Host ''
Write-Host '---- 汇总 ----' -ForegroundColor White
foreach ($item in $passed) { Write-Host "  [PASS] $item" -ForegroundColor Green }
foreach ($item in $skipped) { Write-Host "  [SKIP] $item" -ForegroundColor Yellow }
foreach ($item in $failed) { Write-Host "  [FAIL] $item" -ForegroundColor Red }

if ($failed.Count -gt 0) {
    Write-Host 'CI FAILED' -ForegroundColor Red
    exit 1
}
Write-Host 'CI passed.' -ForegroundColor Green
if ($skipped.Count -gt 0) {
    Write-Host '注意：存在跳过项，跳过不等于通过；发布验收须实际执行显式任务。' -ForegroundColor Yellow
}
exit 0
