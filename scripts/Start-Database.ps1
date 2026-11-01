param(
    [ValidateRange(30, 600)]
    [int]$DockerStartupTimeoutSeconds = 180
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot '.env'))) {
    throw 'Missing .env. Copy .env.example to .env and set unique passwords first.'
}

$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
$dockerCandidates = @(
    "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe",
    "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe"
)
if ($dockerCommand) {
    $docker = $dockerCommand.Source
} else {
    $docker = $dockerCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $docker) { throw 'Docker Desktop is not installed.' }

$desktopCandidates = @(
    "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe",
    "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
)
$desktop = $desktopCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1

function Test-DockerEngine {
    # Capture native stderr without Windows PowerShell treating it as a terminating error.
    $processInfo = New-Object System.Diagnostics.ProcessStartInfo
    $processInfo.FileName = $docker
    # Docker Desktop's proxy can answer info before its container engine is ready.
    $processInfo.Arguments = 'ps --quiet'
    $processInfo.UseShellExecute = $false
    $processInfo.CreateNoWindow = $true
    $processInfo.RedirectStandardOutput = $true
    $processInfo.RedirectStandardError = $true
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $processInfo
    try {
        $null = $process.Start()
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(10000)) {
            $process.Kill()
            $process.WaitForExit()
            return $false
        }
        return ($process.ExitCode -eq 0)
    } finally {
        $process.Dispose()
    }
}

if (-not (Test-DockerEngine)) {
    if (-not $desktop) { throw 'Docker engine is unavailable and Docker Desktop could not be found.' }
    if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        Start-Process -FilePath $desktop -WindowStyle Hidden | Out-Null
    }
    Write-Host 'Waiting for Docker Desktop...'
    $deadline = (Get-Date).AddSeconds($DockerStartupTimeoutSeconds)
    do {
        Start-Sleep -Seconds 3
        $ready = Test-DockerEngine
        if ($ready) { break }
    } while ((Get-Date) -lt $deadline)
    if (-not $ready) {
        throw 'Docker did not become ready. Finish any Windows restart and check Docker Desktop / WSL 2 status.'
    }
}

Push-Location $projectRoot
try {
    & $docker compose config --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Docker Compose configuration is invalid.' }
    & $docker compose up -d --wait --wait-timeout 180 mysql
    if ($LASTEXITCODE -ne 0) { throw 'MySQL startup or health check failed. Run docker compose logs mysql.' }
    # Send SQL over stdin so Windows PowerShell 5 does not strip nested SQL quotes.
    'SELECT VERSION() AS mysql_version, DATABASE() AS database_name, 1 AS connection_ok;' |
        & $docker compose exec -T mysql sh -c 'export MYSQL_PWD=$MYSQL_PASSWORD; exec mysql --protocol=TCP --host=127.0.0.1 --user=$MYSQL_USER --database=$MYSQL_DATABASE'
    if ($LASTEXITCODE -ne 0) { throw 'MySQL connection verification failed.' }
    & $docker compose ps mysql
} finally {
    Pop-Location
}
