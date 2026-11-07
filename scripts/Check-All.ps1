# 兼容入口：完整默认门禁由 scripts/ci.py 统一调度。
# 默认门禁要求独立测试库与默认应用库快照凭据，缺失时返回“未完成”，不会报绿。

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python3' }
& $python (Join-Path $PSScriptRoot 'ci.py')
exit $LASTEXITCODE
