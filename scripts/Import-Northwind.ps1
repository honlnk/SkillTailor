$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
if ($dockerCommand) {
    $docker = $dockerCommand.Source
} else {
    $docker = @(
        "$env:ProgramFiles\Docker\Docker\resources\bin\docker.exe",
        "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin\docker.exe"
    ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $docker) { throw 'Docker Desktop is not installed.' }
$envFile = Join-Path $projectRoot '.env'
if (-not (Test-Path -LiteralPath $envFile)) { throw 'Missing .env. Set up MySQL first.' }

function Invoke-RootQuery([string]$Sql) {
    $result = $Sql | & $docker compose exec -T mysql sh -c 'export MYSQL_PWD=$MYSQL_ROOT_PASSWORD; exec mysql --default-character-set=utf8mb4 --user=root --batch --skip-column-names'
    if ($LASTEXITCODE -ne 0) { throw 'MySQL root query failed.' }
    return $result
}

Push-Location $projectRoot
$stage = '/tmp/skilltailor-northwind-' + [Guid]::NewGuid().ToString('N')
$stageCreated = $false
try {
    $exists = Invoke-RootQuery "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME = 'northwind';"
    if ([int]$exists -ne 0) { throw 'northwind already exists. Import stopped without modifying existing data.' }
    $readerExists = Invoke-RootQuery "SELECT COUNT(*) FROM mysql.user WHERE User = 'northwind_reader' AND Host = '%';"
    if ([int]$readerExists -ne 0) { throw 'northwind_reader already exists. Import stopped without changing this account.' }

    $envText = [System.IO.File]::ReadAllText($envFile)
    $passwordMatch = [regex]::Match($envText, '(?m)^MYSQL_NORTHWIND_PASSWORD=([A-Za-z0-9]{32,128})\r?$')
    if ($passwordMatch.Success) {
        $readerPassword = $passwordMatch.Groups[1].Value
    } elseif ($envText -match '(?m)^MYSQL_NORTHWIND_PASSWORD=') {
        throw 'MYSQL_NORTHWIND_PASSWORD must contain 32-128 letters or digits.'
    } else {
        $bytes = New-Object byte[] 24
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $readerPassword = ([BitConverter]::ToString($bytes)).Replace('-', '')
        [System.IO.File]::AppendAllText($envFile, "`nMYSQL_NORTHWIND_USER=northwind_reader`nMYSQL_NORTHWIND_PASSWORD=$readerPassword`n", [System.Text.UTF8Encoding]::new($false))
    }

    & $docker compose exec -T mysql mkdir -m 700 $stage
    if ($LASTEXITCODE -ne 0) { throw 'Could not create temporary import directory.' }
    $stageCreated = $true
    foreach ($file in @('schema.mysql8.sql', 'northwind-data.sql', 'verify.sql')) {
        & $docker compose cp "database/northwind/$file" "mysql:$stage/$file"
        if ($LASTEXITCODE -ne 0) { throw "Could not copy $file into MySQL container." }
    }

    # Copy SQL as bytes, then read it inside Linux to preserve Unicode on PowerShell 5.
    $importCommand = "export MYSQL_PWD=`$MYSQL_ROOT_PASSWORD; mysql --default-character-set=utf8mb4 --user=root < $stage/schema.mysql8.sql && mysql --default-character-set=utf8mb4 --user=root < $stage/northwind-data.sql"
    & $docker compose exec -T mysql sh -c $importCommand
    if ($LASTEXITCODE -ne 0) { throw 'Northwind import failed. Partial data is preserved for inspection; no database was deleted.' }

    $null = Invoke-RootQuery "CREATE USER 'northwind_reader'@'%' IDENTIFIED BY '$readerPassword'; GRANT SELECT ON northwind.* TO 'northwind_reader'@'%';"
    & $docker compose exec -T mysql sh -c "export MYSQL_PWD=`$MYSQL_ROOT_PASSWORD; exec mysql --default-character-set=utf8mb4 --user=root --batch < $stage/verify.sql"
    if ($LASTEXITCODE -ne 0) { throw 'Northwind verification query failed.' }
    Write-Host 'Northwind imported. Read-only credentials are saved in .env as MYSQL_NORTHWIND_USER / MYSQL_NORTHWIND_PASSWORD.'
} finally {
    if ($stageCreated) {
        & $docker compose exec -T mysql rm -f -- "$stage/schema.mysql8.sql" "$stage/northwind-data.sql" "$stage/verify.sql"
        & $docker compose exec -T mysql rmdir -- $stage
    }
    Pop-Location
}
