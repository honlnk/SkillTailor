# 统一检查入口：后端测试 + 迁移健康 + 前端类型检查与构建
# 用法：powershell -ExecutionPolicy Bypass -File scripts\Check-All.ps1
# 依赖：backend\.venv 已就绪；Node 已安装（脚本会优先使用 .tools\nodejs）。

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$nodeDir = Join-Path $root '.tools\nodejs'
if (Test-Path $nodeDir) {
    $env:PATH = "$nodeDir;$env:PATH"
}

$passed = @()
$failed = @()

Write-Host ''
Write-Host '==> Backend: pytest' -ForegroundColor Cyan
Push-Location (Join-Path $root 'backend')
& '.venv\Scripts\python.exe' -m pytest -q
$code = $LASTEXITCODE
Pop-Location
if ($code -eq 0) { $passed += 'backend pytest' } else { $failed += 'backend pytest' }

Write-Host ''
Write-Host '==> Backend: alembic upgrade head (idempotency)' -ForegroundColor Cyan
Push-Location (Join-Path $root 'backend')
& '.venv\Scripts\alembic.exe' upgrade head
$code = $LASTEXITCODE
Pop-Location
if ($code -eq 0) { $passed += 'backend migrations' } else { $failed += 'backend migrations' }

Write-Host ''
Write-Host '==> Frontend: typecheck (all workspaces)' -ForegroundColor Cyan
npm run typecheck
$code = $LASTEXITCODE
if ($code -eq 0) { $passed += 'frontend typecheck' } else { $failed += 'frontend typecheck' }

Write-Host ''
Write-Host '==> Frontend: build (user-web + admin-web)' -ForegroundColor Cyan
npm run build
$code = $LASTEXITCODE
if ($code -eq 0) { $passed += 'frontend build' } else { $failed += 'frontend build' }

Write-Host ''
foreach ($item in $passed) { Write-Host "  [PASS] $item" -ForegroundColor Green }
foreach ($item in $failed) { Write-Host "  [FAIL] $item" -ForegroundColor Red }

if ($failed.Count -gt 0) {
    Write-Host 'CHECK FAILED' -ForegroundColor Red
    exit 1
}
Write-Host 'All checks passed.' -ForegroundColor Green
exit 0
