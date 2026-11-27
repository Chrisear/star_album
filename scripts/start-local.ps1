param(
    [switch]$InstallDependencies,
    [switch]$NoBrowser,
    [switch]$SmokeTest,
    [switch]$KeepRunning,
    [switch]$Demo,
    [switch]$SamplePhotos,
    [string]$LibraryConfig,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$ApiDir = Join-Path $Root 'apps\api'
$WebDir = Join-Path $Root 'apps\web'
. (Join-Path $PSScriptRoot 'python-runtime.ps1')
$VenvPython = $null
$OriginalLocation = Get-Location
$SavedEnvironment = @{}
foreach ($name in @('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG', 'PHOTO_LIBRARY_LIVE', 'ALBUM_ARCHIVE_DIR', 'ALBUM_GROWTH_DB', 'CORE_ENGINE_API_TARGET', 'STAR_ALBUM_DEV_FIXTURES')) {
    $SavedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$Requirements = Join-Path $ApiDir 'requirements.txt'
$RunDir = Join-Path $Root ('.local-run\' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))

$ApiProcess = $null
$WebProcess = $null

function Fail([string]$Message) {
    Write-Host "[ERROR] $Message" -ForegroundColor Red
    throw $Message
}

function Require-Command([string]$Name, [string]$Hint) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $cmd) { Fail "$Name not found. $Hint" }
    return $cmd.Source
}

function Test-PortInUse([int]$Port) {
    try {
        $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
        return [bool]($listeners | Where-Object { $_.Port -eq $Port } | Select-Object -First 1)
    } catch {
        $probe = New-Object System.Net.Sockets.TcpClient
        try {
            $iar = $probe.BeginConnect('127.0.0.1', $Port, $null, $null)
            $connected = $iar.AsyncWaitHandle.WaitOne(150)
            if ($connected) { $probe.EndConnect($iar) }
            return $connected
        } catch {
            return $false
        } finally {
            $probe.Dispose()
        }
    }
}

function Get-FreePort([int]$StartPort) {
    for ($port = $StartPort; $port -le ($StartPort + 100); $port++) {
        if (-not (Test-PortInUse $port)) { return $port }
    }
    Fail "No free port found from $StartPort to $($StartPort + 100)."
}

function Invoke-Checked([string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory) {
    Push-Location $WorkingDirectory
    try {
        & $FilePath @Arguments
        if ($LASTEXITCODE -ne 0) {
            Fail "Command failed ($LASTEXITCODE): $FilePath $($Arguments -join ' ')"
        }
    } finally {
        Pop-Location
    }
}

function Test-PythonDependencies([string]$PythonExe) {
    $code = @'
import importlib.util, sys
mods = ['fastapi', 'uvicorn', 'pydantic', 'multipart']
missing = [m for m in mods if importlib.util.find_spec(m) is None]
print('missing=' + ','.join(missing) if missing else 'ok')
sys.exit(1 if missing else 0)
'@
    $code | & $PythonExe '-' | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Configure-LocalAlbum {
    # No implicit private config/environment lookup. The default preview is public:
    # Prefer processed samples, then cached public photographs, then built-in artwork.
    $sampleConfig = Join-Path $Root 'data\benchmarks\growth-sample-library\library.config.json'
    $sampleArchive = Join-Path $Root '.local-run\album-growth-samples\archive'
    $sampleManifest = Join-Path $Root 'data\benchmarks\growth-sample-photos\manifest.json'
    if (-not $Demo -and -not $SamplePhotos -and -not $LibraryConfig) {
        $processed = $false
        if (Test-Path -LiteralPath $sampleConfig -PathType Leaf) {
            try {
                $sample = Get-Content -LiteralPath $sampleConfig -Raw -Encoding UTF8 | ConvertFrom-Json
                $sampleData = $sample.data_dir
                if (-not $sampleData) { $sampleData = $sample.dataDir }
                if ($sampleData) {
                    if (-not [System.IO.Path]::IsPathRooted($sampleData)) { $sampleData = Join-Path (Split-Path $sampleConfig -Parent) $sampleData }
                    $processed = Test-Path -LiteralPath (Join-Path $sampleData 'library.sqlite3') -PathType Leaf
                }
            } catch { Write-Host 'Processed public sample config is not ready; checking local demo options.' -ForegroundColor Yellow }
        }
        if ($processed) { $script:LibraryConfig = $sampleConfig }
        elseif ((Test-Path -LiteralPath (Join-Path $sampleArchive 'album.sqlite3') -PathType Leaf) -or
                (Test-Path -LiteralPath $sampleManifest -PathType Leaf)) { $script:SamplePhotos = $true }
        else { $script:Demo = $true }
    }
    $env:ALBUM_GROWTH_DB = Join-Path $Root 'data\growth.sqlite3'
    $env:PHOTO_LIBRARY_LIVE = '1'
    if ($SamplePhotos) {
        if ($Demo -or $LibraryConfig) { Fail '-SamplePhotos cannot be combined with -Demo or -LibraryConfig.' }
        foreach ($name in @('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG')) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
        $env:ALBUM_ARCHIVE_DIR = $sampleArchive
        $env:ALBUM_GROWTH_DB = Join-Path $Root '.local-run\album-growth-samples\data\growth.sqlite3'
        Write-Host 'Public CHILD GROWTH samples: photographs of different children; dates/places simulated, not a real personal growth history; no fabricated AI events.' -ForegroundColor Yellow
        return
    }
    if ($Demo) {
        if ($LibraryConfig) { Fail '-Demo and -LibraryConfig are mutually exclusive. Omit -Demo to preview a real library.' }
        foreach ($name in @('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG')) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
        $env:ALBUM_ARCHIVE_DIR = Join-Path $Root '.local-run\album-demo\archive'
        $env:ALBUM_GROWTH_DB = Join-Path $Root '.local-run\album-demo\data\growth.sqlite3'
        Write-Host 'Built-in demo: using illustrations supplied with the source code.' -ForegroundColor Yellow
        return
    }

    # Only an explicit configuration or the known processed public sample config.
    # Preview checks index/derivative availability, never source_root connectivity.
    $selected = $LibraryConfig
    if (-not [System.IO.Path]::IsPathRooted($selected)) { $selected = Join-Path $Root $selected }
    $selected = [System.IO.Path]::GetFullPath($selected)
    if (-not (Test-Path -LiteralPath $selected -PathType Leaf)) {
        Fail "Prepared library config not found: $selected. Use project.bat preview -Config <existing.json>. Config points to an index (source_id/data_dir); original photos need not be online. No private paths are filled in automatically."
    }
    try {
        $config = Get-Content -LiteralPath $selected -Raw -Encoding UTF8 | ConvertFrom-Json
        $dataDir = $config.data_dir
        if (-not $dataDir) { $dataDir = $config.dataDir }
        $source = $config.source_id
        if ($null -eq $source) { $source = $config.sourceId }
        if ($dataDir -isnot [string] -or [string]::IsNullOrWhiteSpace($dataDir) -or
            $source -isnot [string] -or [string]::IsNullOrWhiteSpace($source)) {
            throw 'source_id and data_dir must be non-empty strings'
        }
        # Match pathlib.expanduser used by the adapter.
        if ($dataDir -eq '~') { $dataDir = $env:USERPROFILE }
        elseif ($dataDir.StartsWith('~\') -or $dataDir.StartsWith('~/')) { $dataDir = Join-Path $env:USERPROFILE $dataDir.Substring(2) }
        if (-not [System.IO.Path]::IsPathRooted($dataDir)) { $dataDir = Join-Path (Split-Path $selected -Parent) $dataDir }
        $dataDir = [System.IO.Path]::GetFullPath($dataDir)
    } catch {
        Fail "Invalid library config: $selected. Use JSON with source_id and data_dir; $($_.Exception.Message)"
    }
    $database = Join-Path $dataDir 'library.sqlite3'
    if (-not (Test-Path -LiteralPath $database -PathType Leaf)) {
        Fail "Prepared library missing: $database. Correct data_dir in $selected or explicitly run project.bat process first, then preview locally before NAS. Preview never scans originals or downloads models; source photos need not be online."
    }
    if ($selected -eq [System.IO.Path]::GetFullPath($sampleConfig)) {
        $env:ALBUM_GROWTH_DB = Join-Path $Root '.local-run\album-processed-growth\data\growth.sqlite3'
    }
    $growth = [System.IO.Path]::GetFullPath($env:ALBUM_GROWTH_DB)
    if ($growth.StartsWith($dataDir.TrimEnd('\') + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
        Fail 'The configured legacy data_dir contains project data/growth.sqlite3. Choose a separate legacy data_dir so growth records never write inside the read-only library.'
    }
    foreach ($name in @('PHOTO_LIBRARY_CONFIG', 'LIBRARY_CONFIG', 'CORE_ENGINE_LIBRARY_CONFIG')) {
        [Environment]::SetEnvironmentVariable($name, $selected, 'Process')
    }
    # The API otherwise prefers an existing album.sqlite3 over legacy_catalog.
    # An unused per-run path prevents stale demo/snapshot archives from masking it.
    $env:ALBUM_ARCHIVE_DIR = Join-Path $RunDir 'legacy-only-no-archive'
    Write-Host "Legacy library (read-only, local live WAL): $selected"
    Write-Host "Growth records: $($env:ALBUM_GROWTH_DB)"
}

function Test-ArchivePreview([string]$ApiUrl, [string]$WebUrl) {
    $timeline = $null
    foreach ($view in @('timeline', 'places', 'themes')) {
        $endpoint = "/api/v1/archive/groups?view=$view"
        $direct = Invoke-RestMethod -Uri "$ApiUrl$endpoint" -TimeoutSec 15
        $proxied = Invoke-RestMethod -Uri "$WebUrl$endpoint" -TimeoutSec 15
        if (-not $direct.available -or -not $proxied.available) {
            Fail 'Archive unavailable. Check the selected config and data_dir/library.sqlite3; preview will not fall back to demo.'
        }
        $expectedDemo = [bool]($Demo -or $SamplePhotos)
        if ([bool]$direct.demo -ne $expectedDemo -or [bool]$proxied.demo -ne $expectedDemo) {
            Fail 'Archive mode mismatch: a demo or stale archive is masking the configured library.'
        }
        $expectedModel = if ($SamplePhotos) { 'public-child-growth-photo-samples-manual-v1' }
                         elseif ($Demo) { 'builtin-vector-demo' }
        if ($expectedModel -and ($direct.model -ne $expectedModel -or $proxied.model -ne $expectedModel)) {
            Fail 'Archive source does not match the selected demo.'
        }
        $directIds = @($direct.groups | ForEach-Object { $_.id }) -join '|'
        $proxyIds = @($proxied.groups | ForEach-Object { $_.id }) -join '|'
        if ($directIds -ne $proxyIds) { Fail "Archive $view groups disagree between API and frontend proxy. If a worker just committed, rerun SmokeTest." }
        Write-Host "[OK] Archive $view groups: $(@($direct.groups).Count) (demo=$($direct.demo))" -ForegroundColor Green
        if ($view -eq 'timeline') { $timeline = $direct }
    }
    if (@($timeline.groups).Count -eq 0) {
        Fail 'The selected source has no active photos. Verify source_id and finish preparing the library, then rerun SmokeTest.'
    }
    $group = [Uri]::EscapeDataString([string]$timeline.groups[0].id)
    $photos = Invoke-RestMethod -Uri "$WebUrl/api/v1/archive/photos?view=timeline&group=$group&limit=1" -TimeoutSec 15
    if (@($photos.photos).Count -eq 0) { Fail 'Archive group has no sample photos. Check the prepared library/source_id.' }
    $sample = $photos.photos[0]
    foreach ($media in @($sample.thumbnailUrl, $sample.previewUrl)) {
        if (-not $media -or -not $media.StartsWith('/api/v1/archive/media/')) { Fail 'Unexpected sample media URL.' }
        foreach ($base in @($ApiUrl, $WebUrl)) {
            try {
                $response = Invoke-WebRequest -Uri "$base$media" -UseBasicParsing -TimeoutSec 15
                if ($response.StatusCode -ne 200 -or $response.RawContentLength -le 0 -or
                    [string]$response.Headers['Content-Type'] -notmatch '^image/') { throw 'Empty or non-image response' }
                if ($SamplePhotos -and [string]$response.Headers['Content-Type'] -notmatch '^image/webp') { throw 'Public photo samples must serve photographic WebP media, not SVG placeholders' }
                if ($Demo -and [string]$response.Headers['Content-Type'] -notmatch '^image/svg\+xml') { throw 'Built-in demo must serve bundled SVG media' }
            } catch {
                Fail "Sample media unavailable: $base$media. Check prepared thumbnail/preview derivatives inside data_dir; no originals are processed by preview. $($_.Exception.Message)"
            }
        }
    }
    Write-Host '[OK] Archive sample thumbnail + preview through API and frontend proxy' -ForegroundColor Green
}

function Resolve-ViteEntry {
    $candidates = @(
        (Join-Path $Root 'node_modules\vite\bin\vite.js'),
        (Join-Path $Root 'apps\web\node_modules\vite\bin\vite.js')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) { return $candidate }
    }
    Fail 'Vite entry not found. Run start-local.ps1 with -InstallDependencies.'
}

function Wait-Http200(
    [string]$Name,
    [string]$Url,
    [System.Diagnostics.Process[]]$Processes,
    [int]$TimeoutSeconds = 60
) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        foreach ($process in $Processes) {
            if ($process -and $process.HasExited) {
                Fail "$Name failed because process PID $($process.Id) exited with code $($process.ExitCode). Check .local-run logs."
            }
        }
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) {
                Write-Host "[OK] $Name -> HTTP 200" -ForegroundColor Green
                return
            }
        } catch {
            # Service may still be starting.
        }
        Start-Sleep -Milliseconds 500
    }
    Fail "$Name did not become ready within $TimeoutSeconds seconds: $Url"
}

function Stop-ProcessTree([System.Diagnostics.Process]$Process, [string]$Name) {
    if (-not $Process) { return }
    try { $Process.Refresh() } catch { return }
    if ($Process.HasExited) { return }
    Write-Host "Stopping $Name (PID $($Process.Id))..."
    & taskkill.exe /PID $Process.Id /T /F | Out-Null
}

try {
    Set-Location $Root
    New-Item -ItemType Directory -Path $RunDir -Force | Out-Null

    $NodeExe = Require-Command 'node.exe' 'Install Node.js LTS and reopen the terminal.'
    $NpmCmd = Require-Command 'npm.cmd' 'Install Node.js LTS and reopen the terminal.'

    # Validate library selection before installing anything or starting processes.
    Configure-LocalAlbum
    Write-Host '[1/6] Resolving project Python >=3.10...'
    $VenvPython = Get-ProjectPython -Root $Root -PythonExe $PythonExe

    $NeedPythonInstall = $InstallDependencies -or (-not (Test-PythonDependencies $VenvPython))
    if ($NeedPythonInstall) {
        Write-Host '[2/6] Installing backend dependencies...'
        Invoke-Checked -FilePath $VenvPython -Arguments @('-m', 'pip', 'install', '-r', $Requirements) -WorkingDirectory $ApiDir
    } else {
        Write-Host '[2/6] Backend dependencies are available.'
    }

    $NpmInstallMarker = Join-Path $Root 'node_modules\.package-lock.json'
    if ($InstallDependencies -or -not (Test-Path $NpmInstallMarker)) {
        Write-Host '[3/6] Installing frontend dependencies...'
        Invoke-Checked -FilePath $NpmCmd -Arguments @('ci') -WorkingDirectory $Root
    } else {
        Write-Host '[3/6] Frontend dependencies are available.'
    }

    if ($Demo) {
        Invoke-Checked -FilePath $VenvPython -Arguments @((Join-Path $PSScriptRoot 'prepare_demo_album.py'), '--output', $env:ALBUM_ARCHIVE_DIR) -WorkingDirectory $Root
    } elseif ($SamplePhotos -and -not (Test-Path -LiteralPath (Join-Path $env:ALBUM_ARCHIVE_DIR 'album.sqlite3') -PathType Leaf)) {
        & $VenvPython -c "import importlib.util, sys; sys.exit(importlib.util.find_spec('PIL') is None)"
        if ($LASTEXITCODE -ne 0) {
            Invoke-Checked -FilePath $VenvPython -Arguments @('-m', 'pip', 'install', 'Pillow>=11,<13') -WorkingDirectory $ApiDir
        }
        # Cache-only rebuild. Public media downloads require the separate --download action.
        Invoke-Checked -FilePath $VenvPython -Arguments @((Join-Path $PSScriptRoot 'prepare_growth_album.py'), '--output', $env:ALBUM_ARCHIVE_DIR) -WorkingDirectory $Root
    }
    $ViteEntry = Resolve-ViteEntry
    $ApiPort = Get-FreePort 8000
    $WebPort = Get-FreePort 5173
    $ApiUrl = "http://127.0.0.1:$ApiPort"
    $WebUrl = "http://127.0.0.1:$WebPort"

    Write-Host "[4/6] Selected ports: API=$ApiPort WEB=$WebPort"
    if ($ApiPort -ne 8000) { Write-Host '      Port 8000 is occupied; existing process was left untouched.' -ForegroundColor Yellow }
    if ($WebPort -ne 5173) { Write-Host '      Port 5173 is occupied; existing process was left untouched.' -ForegroundColor Yellow }

    $ApiStdout = Join-Path $RunDir 'api.stdout.log'
    $ApiStderr = Join-Path $RunDir 'api.stderr.log'
    $WebStdout = Join-Path $RunDir 'web.stdout.log'
    $WebStderr = Join-Path $RunDir 'web.stderr.log'
    foreach ($log in @($ApiStdout, $ApiStderr, $WebStdout, $WebStderr)) {
        Set-Content -Path $log -Value '' -Encoding UTF8
    }

    Write-Host '[5/6] Starting backend and frontend...'
    $ApiArgs = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$ApiPort")
    $ApiProcess = Start-Process -FilePath $VenvPython -ArgumentList $ApiArgs -WorkingDirectory $ApiDir -PassThru -WindowStyle Hidden -RedirectStandardOutput $ApiStdout -RedirectStandardError $ApiStderr

    $env:CORE_ENGINE_API_TARGET = $ApiUrl
    $env:STAR_ALBUM_DEV_FIXTURES = '0'
    $WebArgs = @(('"' + $ViteEntry + '"'), '--host', '127.0.0.1', '--port', "$WebPort", '--strictPort')
    $WebProcess = Start-Process -FilePath $NodeExe -ArgumentList $WebArgs -WorkingDirectory $WebDir -PassThru -WindowStyle Hidden -RedirectStandardOutput $WebStdout -RedirectStandardError $WebStderr

    Write-Host '[6/6] Waiting for services to become ready...'
    Wait-Http200 -Name 'Backend health' -Url "$ApiUrl/api/v1/health" -Processes @($ApiProcess)
    Wait-Http200 -Name 'Frontend home' -Url "$WebUrl/" -Processes @($WebProcess)
    $entryResponse = Invoke-WebRequest -Uri "$WebUrl/" -UseBasicParsing -TimeoutSec 5
    if ($entryResponse.Content -notmatch '/src/main.tsx') { Fail 'Frontend home is not the expected application entry.' }
    Wait-Http200 -Name 'Frontend React entry' -Url "$WebUrl/src/main.tsx" -Processes @($WebProcess)
    Wait-Http200 -Name 'Frontend API proxy' -Url "$WebUrl/api/v1/health" -Processes @($ApiProcess, $WebProcess)
    Test-ArchivePreview -ApiUrl $ApiUrl -WebUrl $WebUrl

    Write-Host ''
    Write-Host 'Core Engine is ready.' -ForegroundColor Cyan
    Write-Host "Web : $WebUrl"
    Write-Host "API : $ApiUrl/docs"
    Write-Host "Logs: $RunDir"

    if ($SmokeTest) {
        Write-Host 'SmokeTest passed. Services will now stop.' -ForegroundColor Green
        return
    }

    if (-not $NoBrowser) {
        Start-Process $WebUrl | Out-Null
    }

    if ($KeepRunning) {
        Write-Host 'Background preview active. Use project.bat stop to stop this project.' -ForegroundColor Green
        while ($true) {
            $ApiProcess.Refresh()
            $WebProcess.Refresh()
            if ($ApiProcess.HasExited -or $WebProcess.HasExited) {
                Write-Host 'A preview service stopped; cleaning up this session.'
                break
            }
            Start-Sleep -Seconds 2
        }
    } else {
        Read-Host 'Press Enter to stop' | Out-Null
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    Stop-ProcessTree $WebProcess 'Web'
    Stop-ProcessTree $ApiProcess 'API'
    foreach ($name in $SavedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($name, $SavedEnvironment[$name], 'Process')
    }
    Set-Location $OriginalLocation
}
