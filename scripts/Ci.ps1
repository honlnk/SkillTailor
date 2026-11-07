# 统一 CI 的 PowerShell 兼容入口。真实调度与结构化汇总见 scripts/ci.py。
param(
    [switch]$Quick,
    [switch]$WithBrowser,
    [switch]$RealModel
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if ($Quick -and ($WithBrowser -or $RealModel)) {
    Write-Host '快速门禁与显式在线任务互斥，请分别执行。' -ForegroundColor Red
    exit 2
}
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python3' }
$arguments = @((Join-Path $PSScriptRoot 'ci.py'))
if ($Quick) { $arguments += '--quick' }
if ($WithBrowser) { $arguments += '--online' }
if ($RealModel) { $arguments += '--real-model' }
& $python @arguments
exit $LASTEXITCODE
