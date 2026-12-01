#Requires -Version 5.1
<#
.SYNOPSIS
    Deploy OraPulse to an Oracle Linux server over SSH/SFTP.

.DESCRIPTION
    Builds the frontend on this workstation, packages the backend sources, the built
    frontend (frontend/dist), and the server scripts, uploads the archive to
    /home/ek-bi/orapulse, and restarts the selected components.

    The deployment server is treated as offline. It does not run uv, npm, or any
    dependency install/build command. The existing backend virtual environment
    (backend/.venv) and its installed packages are verified and reused, and only the
    built HTML/CSS/JavaScript from frontend/dist is uploaded for the UI.

    Secrets are never put in the archive. The backend environment is uploaded separately
    from deploy/.env.server (Git-ignored). -ApiBaseUrl is compiled into the frontend
    locally before the bundle is uploaded.

.EXAMPLE
    .\deploy.ps1

.EXAMPLE
    .\deploy.ps1 -Start none
    # Build locally, upload, and verify only; migrate and start manually afterwards.

.EXAMPLE
    .\deploy.ps1 -SkipFrontendBuild
    # Upload the existing frontend/dist without rebuilding it locally.

.EXAMPLE
    .\deploy.ps1 -NodeBin /home/oracle/.nvm/versions/node/v26.13.1/bin/node
    # Pass an explicit server Node path when non-interactive SSH cannot discover it.

.EXAMPLE
    .\deploy.ps1 -Start api,frontend
    # Host the API and static UI without starting the collector on this server.

.EXAMPLE
    .\deploy.ps1 -ApplyMigrations -ForceEnv
    # Replace the server environment file and apply pending migrations, then restart.
#>
[CmdletBinding()]
param(
    [string]$ServerHost = '172.29.32.39',
    [string]$RemoteUser = 'oracle',
    [string]$RemotePath = '/home/ek-bi/orapulse',
    [string]$ApiBaseUrl = '',
    [ValidateSet('all', 'api', 'frontend', 'collector', 'none')]
    [string[]]$Start = @('all'),
    [string]$SshKey = '',
    [string]$NodeBin = '',
    [switch]$ApplyMigrations,
    [switch]$SkipSetup,
    [switch]$SkipFrontendBuild,
    [switch]$SkipEnvUpload,
    [switch]$ForceEnv
)

$ErrorActionPreference = 'Stop'
# ssh/scp write progress and host warnings to stderr; only their exit codes matter here.
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}

# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

$repoRoot = $PSScriptRoot
$apiBaseUrlWasSpecified = -not [string]::IsNullOrWhiteSpace($ApiBaseUrl)
if ([string]::IsNullOrWhiteSpace($ApiBaseUrl)) {
    $ApiBaseUrl = "http://${ServerHost}:8000"
}
if ($RemotePath.Length -gt 1) {
    $RemotePath = $RemotePath.TrimEnd('/')
}

$Start = @($Start | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
if ($Start.Count -eq 0) {
    $Start = @('all')
}
if ($Start -contains 'none' -and $Start.Count -gt 1) {
    throw "'none' cannot be combined with other components in -Start."
}
$startArg = ($Start -join ' ')
$willStart = -not ($Start.Count -eq 1 -and $Start[0] -eq 'none')

if ($ServerHost -notmatch '^[A-Za-z0-9][A-Za-z0-9._:-]*$') {
    throw "ServerHost contains unsupported characters: $ServerHost"
}
if ($RemoteUser -notmatch '^[A-Za-z_][A-Za-z0-9._-]*$') {
    throw "RemoteUser contains unsupported characters: $RemoteUser"
}
if ($RemotePath -notmatch '^/[A-Za-z0-9._/-]*[A-Za-z0-9._-]$') {
    throw "RemotePath must be a plain absolute POSIX path (letters, digits, '.', '_', '-', '/'): $RemotePath"
}
if (-not [string]::IsNullOrWhiteSpace($NodeBin) -and
    $NodeBin -notmatch '^/[A-Za-z0-9._/-]*[A-Za-z0-9._-]$') {
    throw "NodeBin must be a plain absolute POSIX path (letters, digits, '.', '_', '-', '/'): $NodeBin"
}

$apiUri = $null
if (-not [Uri]::TryCreate($ApiBaseUrl, [UriKind]::Absolute, [ref]$apiUri) -or
    $apiUri.Scheme -notin @('http', 'https') -or
    $apiUri.AbsolutePath -ne '/' -or
    $apiUri.Query -or
    $apiUri.Fragment -or
    $apiUri.UserInfo) {
    throw "ApiBaseUrl must be an HTTP(S) origin without credentials, path, query, or fragment: $ApiBaseUrl"
}

foreach ($tool in @('ssh', 'scp', 'tar')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Required command '$tool' was not found on PATH."
    }
}

$sshArgs = @('-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3')
$scpArgs = @('-o', 'ConnectTimeout=10')
if (-not [string]::IsNullOrWhiteSpace($SshKey)) {
    if (-not (Test-Path -LiteralPath $SshKey)) {
        throw "SSH key not found: $SshKey"
    }
    $sshArgs += @('-i', $SshKey)
    $scpArgs += @('-i', $SshKey)
}

$remoteTarget = "${RemoteUser}@${ServerHost}"
$remoteNodeEnv = ''
if (-not [string]::IsNullOrWhiteSpace($NodeBin)) {
    $remoteNodeEnv = "env ORAPULSE_NODE_BIN='$NodeBin' "
}

function Invoke-Ssh {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [switch]$AllowFailure
    )
    & ssh @sshArgs $remoteTarget $Command
    $exitCode = $LASTEXITCODE
    if ($exitCode -ne 0 -and -not $AllowFailure) {
        throw "Remote command failed with exit code $exitCode.`nCommand: $Command"
    }
}

function Test-RemotePath {
    param([Parameter(Mandatory = $true)][string]$Path)
    & ssh @sshArgs $remoteTarget "test -e '$Path'"
    return ($LASTEXITCODE -eq 0)
}

function Copy-ToServer {
    param(
        [Parameter(Mandatory = $true)][string]$LocalPath,
        [Parameter(Mandatory = $true)][string]$RemoteDestination
    )
    & scp @scpArgs $LocalPath "${remoteTarget}:${RemoteDestination}"
    if ($LASTEXITCODE -ne 0) {
        throw "Upload failed (exit $LASTEXITCODE): $LocalPath -> ${remoteTarget}:${RemoteDestination}"
    }
}

function Assert-LocalNodeVersion {
    $nodeVersion = (& node -p 'process.versions.node').Trim()
    if ($LASTEXITCODE -ne 0) {
        throw 'Failed to read the local Node.js version.'
    }
    $parsedVersion = $null
    if (-not [Version]::TryParse($nodeVersion, [ref]$parsedVersion) -or
        $parsedVersion -lt [Version]'22.12.0') {
        throw "Node.js $nodeVersion is too old; the frontend requires >= 22.12.0."
    }
    return $nodeVersion
}

function Build-LocalFrontend {
    foreach ($tool in @('node', 'npm')) {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            throw "Required local command '$tool' was not found on PATH. Install Node.js 22.12+ (with npm) or pass -SkipFrontendBuild with an existing frontend/dist."
        }
    }

    $nodeVersion = Assert-LocalNodeVersion
    $frontendDir = Join-Path $repoRoot 'frontend'

    if (-not (Test-Path -LiteralPath (Join-Path $frontendDir 'node_modules'))) {
        Write-Host 'Installing frontend dependencies locally (npm ci)...' -ForegroundColor Cyan
        Push-Location $frontendDir
        try {
            & npm ci
            if ($LASTEXITCODE -ne 0) {
                throw "npm ci failed with exit code $LASTEXITCODE. Install the frontend dependencies locally, then retry; the offline server cannot install them."
            }
        } finally {
            Pop-Location
        }
    }

    $previousApiBaseUrl = $env:VITE_API_BASE_URL
    try {
        $env:VITE_API_BASE_URL = $ApiBaseUrl
        Write-Host "Building frontend locally (Node.js $nodeVersion, VITE_API_BASE_URL=$ApiBaseUrl)..." -ForegroundColor Cyan
        Push-Location $frontendDir
        try {
            & npm run build
            if ($LASTEXITCODE -ne 0) {
                throw "npm run build failed with exit code $LASTEXITCODE."
            }
        } finally {
            Pop-Location
        }
    } finally {
        if ($null -eq $previousApiBaseUrl) {
            Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
        } else {
            $env:VITE_API_BASE_URL = $previousApiBaseUrl
        }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $frontendDir 'dist/index.html'))) {
        throw 'The frontend build did not produce frontend/dist/index.html.'
    }
}

# ---------------------------------------------------------------------------
# Archive
# ---------------------------------------------------------------------------

$includePaths = @(
    'backend/src',
    'backend/alembic',
    'backend/pyproject.toml',
    'backend/uv.lock',
    'backend/alembic.ini',
    'backend/README.md',
    'frontend/dist',
    'scripts/server',
    'deploy/.env.server.example',
    'deploy/README.md',
    'README.md'
)

if ($SkipFrontendBuild) {
    if (-not (Test-Path -LiteralPath (Join-Path $repoRoot 'frontend/dist/index.html'))) {
        throw 'frontend/dist/index.html is missing. Build the frontend locally or omit -SkipFrontendBuild.'
    }
    if ($apiBaseUrlWasSpecified) {
        Write-Warning '-SkipFrontendBuild uploads the existing frontend/dist unchanged; -ApiBaseUrl only takes effect when the bundle is rebuilt.'
    }
    Write-Host 'Using the existing frontend build in frontend/dist (-SkipFrontendBuild).' -ForegroundColor Yellow
} else {
    Build-LocalFrontend
}

foreach ($relativePath in $includePaths) {
    if (-not (Test-Path -LiteralPath (Join-Path $repoRoot $relativePath))) {
        throw "Required deployment path is missing: $relativePath"
    }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$archive = Join-Path ([System.IO.Path]::GetTempPath()) "orapulse-deploy-$stamp.tar.gz"
$remoteArchive = "/tmp/orapulse-deploy-$stamp.tar.gz"

Write-Host "Creating deployment archive..." -ForegroundColor Cyan
$tarArguments = @(
    '-czf', $archive,
    '-C', $repoRoot,
    '--exclude=*__pycache__*',
    '--exclude=*.pyc',
    '--exclude=*.tsbuildinfo',
    '--exclude=*.log'
) + $includePaths
& tar @tarArguments
if ($LASTEXITCODE -ne 0) {
    throw 'Failed to create the deployment archive.'
}

try {
    # -----------------------------------------------------------------------
    # Upload and extract
    # -----------------------------------------------------------------------

    Write-Host "Checking SSH access to $remoteTarget ..." -ForegroundColor Cyan
    Invoke-Ssh "set -e; mkdir -p '$RemotePath/logs' '$RemotePath/run'; chmod 700 '$RemotePath/logs' '$RemotePath/run'; test -w '$RemotePath'"

    if ($willStart -and (Test-RemotePath "$RemotePath/scripts/server/orapulse.sh")) {
        Write-Host "Stopping $startArg before replacing files (best effort)..." -ForegroundColor Cyan
        Invoke-Ssh "bash '$RemotePath/scripts/server/orapulse.sh' stop $startArg" -AllowFailure
    }

    Write-Host "Uploading archive ($([Math]::Round((Get-Item -LiteralPath $archive).Length / 1KB)) KiB)..." -ForegroundColor Cyan
    Copy-ToServer $archive $remoteArchive
    Invoke-Ssh "tar -xzf '$remoteArchive' -C '$RemotePath' && rm -f '$remoteArchive'"
    Write-Host "Files extracted to $RemotePath" -ForegroundColor Green

    # -----------------------------------------------------------------------
    # Environment files
    # -----------------------------------------------------------------------

    $remoteEnv = "$RemotePath/backend/.env"
    $remoteEnvExists = Test-RemotePath $remoteEnv

    if (-not $SkipEnvUpload) {
        $localEnv = Join-Path $repoRoot 'deploy/.env.server'
        if (Test-Path -LiteralPath $localEnv) {
            if ($remoteEnvExists -and -not $ForceEnv) {
                Write-Warning "Remote $remoteEnv already exists; keeping the server copy. Use -ForceEnv to overwrite it."
            } else {
                Write-Host "Uploading deploy/.env.server to ${remoteEnv} ..." -ForegroundColor Cyan
                Copy-ToServer $localEnv $remoteEnv
                Invoke-Ssh "chmod 600 '$remoteEnv' && sed -i 's/\r`$//' '$remoteEnv'"
                $remoteEnvExists = $true
            }
        } else {
            Write-Warning "deploy/.env.server not found. Copy deploy/.env.server.example to deploy/.env.server and fill in real values (see deploy/README.md)."
        }
    }

    if (-not $remoteEnvExists -and $willStart) {
        throw "The server has no backend/.env. Create deploy/.env.server locally, or deploy with -Start none, configure $remoteEnv on the server, then start the services manually."
    }

    # Windows checkouts can carry CRLF; normalize shell scripts and unit files.
    Invoke-Ssh "find '$RemotePath/scripts/server' -type f \( -name '*.sh' -o -name '*.service' \) -exec sed -i 's/\r`$//' {} + ; find '$RemotePath/scripts/server' -type f -name '*.sh' -exec chmod +x {} +"

    # -----------------------------------------------------------------------
    # Setup, migrations, start
    # -----------------------------------------------------------------------

    if (-not $SkipSetup) {
        Write-Host "Verifying the pre-provisioned server environment..." -ForegroundColor Cyan
        Write-Host "(existing backend/.venv and uploaded frontend/dist; no uv, npm, or network)" -ForegroundColor DarkGray
        Invoke-Ssh "${remoteNodeEnv}bash '$RemotePath/scripts/server/setup.sh'"
    } else {
        Write-Host "Skipping server environment verification (-SkipSetup)." -ForegroundColor Yellow
    }

    if ($ApplyMigrations) {
        Write-Host "Stopping services before applying migrations..." -ForegroundColor Cyan
        Invoke-Ssh "bash '$RemotePath/scripts/server/orapulse.sh' stop all" -AllowFailure
        Write-Host "Applying Alembic migrations..." -ForegroundColor Cyan
        Invoke-Ssh "bash '$RemotePath/scripts/server/migrate.sh' --apply"
    }

    if ($willStart) {
        Write-Host "Restarting OraPulse components: $startArg" -ForegroundColor Cyan
        Invoke-Ssh "${remoteNodeEnv}bash '$RemotePath/scripts/server/orapulse.sh' restart $startArg"
        Invoke-Ssh "bash '$RemotePath/scripts/server/orapulse.sh' status"
    } else {
        Write-Host "Skipping service start (-Start none)." -ForegroundColor Yellow
    }

    # -----------------------------------------------------------------------
    # Summary
    # -----------------------------------------------------------------------

    Write-Host ''
    Write-Host 'Deployment complete.' -ForegroundColor Green
    Write-Host "  Server:   ${remoteTarget}:${RemotePath}"
    Write-Host "  API:      $ApiBaseUrl  (health: /health/live, /health/ready)"
    Write-Host "  Frontend: http://${ServerHost}:5173"
    Write-Host "  Logs:     $RemotePath/logs/{api,collector,frontend}.log"
    Write-Host "  Control:  ssh $remoteTarget 'bash $RemotePath/scripts/server/orapulse.sh status'"
    if (-not $ApplyMigrations) {
        Write-Host ''
        Write-Host 'If this was a first deployment, review and apply migrations (explicitly):' -ForegroundColor Yellow
        Write-Host "  ssh $remoteTarget 'bash $RemotePath/scripts/server/migrate.sh --check'"
        Write-Host "  ssh $remoteTarget 'bash $RemotePath/scripts/server/migrate.sh --apply'"
    }
}
finally {
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
}
