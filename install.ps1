# Fresh portable installation: Windows PowerShell or PowerShell 7.
[CmdletBinding()]
param(
    [ValidateRange(1024,65535)][int]$WebPort = 8090,
    [ValidateRange(1024,65535)][int]$ManagerPort = 8091,
    [ValidateSet('linux/amd64','linux/arm64')][string]$Platform
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed (exit $LASTEXITCODE). See its output above and README-PORTABLE.md." }
}
function Random-Hex {
    $b = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($b) } finally { $rng.Dispose() }
    return (($b | ForEach-Object { $_.ToString('x2') }) -join '')
}
if ($WebPort -eq $ManagerPort) { throw 'Choose two different ports.' }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw 'Install Docker Desktop and choose Linux containers first.' }
if ($env:DOCKER_HOST) { throw 'Use the local Docker context; remove DOCKER_HOST before installing.' }
Invoke-Docker compose version
$dockerHost = ((Invoke-Docker context inspect --format '{{.Endpoints.docker.Host}}') -join '').Trim()
if ($dockerHost -notmatch '^(npipe|unix)://') { throw 'Use your local Docker Desktop Linux-container context.' }
Write-Host 'Checking the local Docker engine. If it does not respond, press Ctrl+C and restart Docker Desktop normally.'
$engine = ((Invoke-Docker info --format '{{.OSType}}/{{.Architecture}}') -join '').Trim()
$driveRoot = [IO.Path]::GetPathRoot($PSScriptRoot)
$driveInfo = [IO.DriveInfo]::new($driveRoot)
if ($driveInfo.DriveType -ne [IO.DriveType]::Fixed) { throw 'Extract the source to a fixed local drive, not a network or removable drive.' }
$availableGiB = [math]::Floor($driveInfo.AvailableFreeSpace / 1GB)
Write-Host "Available space on installation drive: $availableGiB GiB."
if ($availableGiB -lt 10) { throw 'Less than 10 GiB free. Free space first (30 GiB or more recommended). Do not prune Docker volumes.' }
if ($availableGiB -lt 30) { Write-Warning 'Less than 30 GiB free. First builds may need more space.' }
Write-Host 'Check Docker Desktop/WSL disk image capacity as well; it may be on another drive.'
switch -Regex ($engine) {
    '^linux/(arm64|aarch64)$' { $native='linux/arm64'; break }
    '^linux/(amd64|x86_64)$' { $native='linux/amd64'; break }
    default { throw "Unsupported engine ($engine). Switch Docker Desktop to Linux containers." }
}
foreach ($key in @('FHP_PLATFORM','FHP_WEB_PORT','FHP_MANAGER_PORT','FHP_DB_PASSWORD','FHP_JWT_SECRET','FHP_MEILI_KEY','FHP_LLM_BASE_URL','FHP_LLM_API_KEY','FHP_LLM_MODEL','FHP_ASSISTANT_MODEL')) {
    Remove-Item -LiteralPath "Env:$key" -ErrorAction SilentlyContinue
}
$envFile = Join-Path $PSScriptRoot '.env.personal'
function Read-Config {
    $c=@{}
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match '^([A-Z_]+)=(.*)$') { $c[$Matches[1]]=$Matches[2] }
    }
    return $c
}
if (-not (Test-Path -LiteralPath $envFile)) {
    $volumes = (Invoke-Docker volume ls --filter 'label=com.docker.compose.project=freehire-personal' --format '{{.Name}}') -join ''
    $containers = (Invoke-Docker ps -a --filter 'label=com.docker.compose.project=freehire-personal' --format '{{.Names}}') -join ''
    if ($volumes -or $containers) { throw 'Existing project data found without .env.personal. Use its original installation folder or restore the original configuration.' }
    if (-not $Platform) { $Platform=$native }
    $lines=@(
        "FHP_PLATFORM=$Platform", "FHP_WEB_PORT=$WebPort", "FHP_MANAGER_PORT=$ManagerPort",
        "FHP_DB_PASSWORD=$(Random-Hex)", "FHP_JWT_SECRET=$(Random-Hex)", "FHP_MEILI_KEY=$(Random-Hex)",
        'FHP_LLM_BASE_URL=', 'FHP_LLM_API_KEY=', 'FHP_LLM_MODEL=', 'FHP_ASSISTANT_MODEL='
    )
    $temp=Join-Path $PSScriptRoot ('.env.personal.'+[guid]::NewGuid().ToString('N'))
    try {
        # No BOM: compatible with Compose and Unix tools. Move refuses an existing path.
        [IO.File]::WriteAllLines($temp,[string[]]$lines,(New-Object System.Text.UTF8Encoding($false)))
        [IO.File]::Move($temp,$envFile)
    } finally { if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp } }
}
$config=Read-Config
if ($PSBoundParameters.ContainsKey('WebPort') -and "$WebPort" -ne $config.FHP_WEB_PORT) { throw 'Saved web port differs; refusing to change the existing installation.' }
if ($PSBoundParameters.ContainsKey('ManagerPort') -and "$ManagerPort" -ne $config.FHP_MANAGER_PORT) { throw 'Saved manager port differs.' }
if ($PSBoundParameters.ContainsKey('Platform') -and $Platform -ne $config.FHP_PLATFORM) { throw 'Saved platform differs. Do not change the database architecture in place.' }
foreach ($key in @('FHP_DB_PASSWORD','FHP_JWT_SECRET','FHP_MEILI_KEY')) {
    if ($config[$key] -notmatch '^[a-f0-9]{64}$') { throw "Missing or invalid $key; restore the original .env.personal." }
}
$WebPort=[int]$config.FHP_WEB_PORT; $ManagerPort=[int]$config.FHP_MANAGER_PORT; $Platform=$config.FHP_PLATFORM
if ($WebPort -lt 1024 -or $WebPort -gt 65535 -or $ManagerPort -lt 1024 -or $ManagerPort -gt 65535 -or $WebPort -eq $ManagerPort -or $Platform -notin @('linux/amd64','linux/arm64')) { throw 'Invalid saved ports/platform.' }
$compose=@('compose','--project-name','freehire-personal','--env-file',$envFile,'-f','compose.portable.yml')
Invoke-Docker @compose config --quiet
Write-Host "Building for $Platform. First build may take many minutes, depending on your computer and internet connection."
Invoke-Docker @compose pull db redis meilisearch s3 s3-init
Invoke-Docker @compose build app web
Write-Host 'Starting private services and preparing the database/index...'
Invoke-Docker @compose stop personal-sync
Invoke-Docker @compose rm -f setup
Invoke-Docker @compose up -d --no-build
$ready=$false
for ($i=0; $i -lt 90; $i++) {
    try {
        # Loopback only; do not print the manager's local token or other API data.
        $null=Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:$WebPort/health" -TimeoutSec 5
        $null=Invoke-WebRequest -UseBasicParsing -Uri "http://localhost:$ManagerPort/api/state" -TimeoutSec 5
        $ready=$true; break
    } catch { Start-Sleep -Seconds 2 }
}
if (-not $ready) { throw 'Browser services are not ready. See README-PORTABLE.md for logs.' }
Invoke-Docker @compose ps -a
Write-Host "FreeHire: http://localhost:$WebPort"
Write-Host "Sync Manager: http://localhost:$ManagerPort"
Write-Host 'Open the Sync Manager and add your first personal search.'
