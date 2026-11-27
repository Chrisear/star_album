# The only user-facing dispatcher. Preview never processes photos or downloads models.
[CmdletBinding()]
param(
    [ValidateSet('menu','help','preview','stop','status','index','process','library-export','update','deploy','nas','source','check')]
    [string]$Command = 'preview',
    [string]$Config,
    [string]$PythonExe,
    [switch]$NoBrowser,
    [switch]$SmokeTest,
    [switch]$KeepRunning,
    [switch]$InstallDependencies,
    [switch]$Offline,
    [int]$Limit = 0,
    [ValidateSet('AUTO','CPU','GPU','NPU')][string]$Device = 'AUTO',
    [int]$Batch = 0,
    [string]$Output,
    [switch]$IncludePrivateData
)
$ErrorActionPreference = 'Stop'
$Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$SampleConfig = Join-Path $Root 'data\benchmarks\growth-sample-library\library.config.json'
. (Join-Path $PSScriptRoot 'python-runtime.ps1')

function Show-Help {
    Write-Host @'
Usage: project.bat <command> [options]
Double-click project.bat to start local preview. Run project.bat menu for all commands.

  preview        Local preview: processed public sample library when ready,
                 otherwise cached public photos or built-in illustrations.
                 -Config selects a prepared library.
  process        Explicit local SigLIP processing; public samples by default.
                 -Config selects your explicitly configured source. Preview locally before NAS.
  update         Refresh the album end to end: incremental process -> export ->
                 push to the deployment share when it is reachable. Refresh the
                 browser afterwards; no container restart needed.
  deploy         Push code only (backend/, web/, compose) to the deployment
                 share selected by -Output or STAR_ALBUM_DEPLOY_SHARE.
                 Keeps config/, data/, state/ and .env. Then rebuild
                 containers on the NAS with: docker compose up -d --build
  stop           Stop only API/Web services belonging to this project
  status         Read existing library status; defaults to processed public samples
  nas            Build code-only NAS update ZIP (after local acceptance)
  source         Export source ZIP, without photo data/models
  library-export Export index + derivatives; requires -IncludePrivateData
  check          Run checks and offline unit/export tests
  help           Show this help; no setup or processing

Advanced (not daily menu):
  index -Config  Index an explicitly selected source without model inference
  Public photo first preparation is explicit network only:
    apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py --download

Options:
  -Config <json> -PythonExe <python.exe> -Output <new.zip>
  -NoBrowser -SmokeTest -KeepRunning -InstallDependencies (preview only)
  -Device AUTO|CPU|GPU|NPU -Batch <N> -Limit <N> (process/update)
  -Output <dir> (deploy/update: deployment share; nas/source: new ZIP path)
  -Offline (advanced index), -IncludePrivateData (library-export)

No command runs a model on page open. No original photos are needed for prepared-library preview.
'@
}

function Resolve-ConfigPath([string]$Value) {
    if (-not [System.IO.Path]::IsPathRooted($Value)) { $Value = Join-Path $Root $Value }
    return [System.IO.Path]::GetFullPath($Value)
}

function Test-PreparedSampleLibrary {
    if (-not (Test-Path -LiteralPath $SampleConfig -PathType Leaf)) { return $false }
    try {
        $sample = Get-Content -LiteralPath $SampleConfig -Raw -Encoding UTF8 | ConvertFrom-Json
        $directory = $sample.data_dir
        if (-not $directory) { $directory = $sample.dataDir }
        if (-not $directory) { return $false }
        if (-not [System.IO.Path]::IsPathRooted($directory)) { $directory = Join-Path (Split-Path $SampleConfig -Parent) $directory }
        return (Test-Path -LiteralPath (Join-Path $directory 'library.sqlite3') -PathType Leaf)
    } catch { return $false }
}

function Invoke-ChildScript([string]$Name, [hashtable]$Options) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot $Name))
    foreach ($key in $Options.Keys) {
        $value = $Options[$key]
        if ($value -is [bool]) { if ($value) { $arguments += '-' + $key } }
        elseif ($null -ne $value -and [string]$value -ne '') { $arguments += @("-$key", [string]$value) }
    }
    & powershell.exe @arguments | Out-Host
    return $LASTEXITCODE
}

function Invoke-PythonStep([string]$Python, [string[]]$Arguments, [string]$Directory = $Root) {
    Push-Location $Directory
    try {
        & $Python @Arguments | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Command failed (exit $LASTEXITCODE): python $($Arguments -join ' ')" }
    } finally { Pop-Location }
}

function Get-GrowthFingerprint([string]$Database, [string]$PythonExe) {
    # Returns a stable "count:ids" summary of saved growth events. Used to prove a
    # library push did not disturb family history; a byte hash is too brittle.
    $script = @'
import json, sqlite3, sys
try:
    db = sqlite3.connect(sys.argv[1])
    rows = db.execute("SELECT id FROM growth_event_edits WHERE deleted=0 ORDER BY id").fetchall()
    print(f"{len(rows)}:{','.join(r[0] for r in rows)}")
except Exception:
    print("unknown")
'@
    $temp = Join-Path ([System.IO.Path]::GetTempPath()) ('growth-fp-' + [guid]::NewGuid().ToString('N') + '.py')
    try {
        Set-Content -LiteralPath $temp -Value $script -Encoding UTF8
        $python = $PythonExe
        if (-not $python) { $python = Get-ProjectPython -Root $Root -PythonExe $PythonExe }
        $out = & $python -B $temp $Database 2>$null
        if ($LASTEXITCODE -eq 0 -and $out) { return ([string]$out).Trim() }
        return 'unreadable'
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue }
    }
}

function Invoke-Action([string]$Action) {
    if (($Limit -ne 0 -and ($Limit -lt 1 -or $Action -notin @('index','process','update'))) -or
        ($Batch -ne 0 -and ($Batch -lt 1 -or $Action -notin @('process','update'))) -or
        ($Device -ne 'AUTO' -and $Action -notin @('process','update')) -or
        ($Offline -and $Action -ne 'index')) {
        Write-Host '[ERROR] Positive -Limit requires index/process; positive -Batch and -Device require process; -Offline is index-only.'
        return 2
    }
    if ($Action -eq 'library-export' -and -not $IncludePrivateData) {
        Write-Host '[ERROR] Private data export requires explicit -IncludePrivateData.'
        return 2
    }
    switch ($Action) {
        'help' { Show-Help; return 0 }
        'preview' {
            return Invoke-ChildScript 'start-local.ps1' @{
                LibraryConfig = $Config; PythonExe = $PythonExe
                NoBrowser = [bool]$NoBrowser; SmokeTest = [bool]$SmokeTest; KeepRunning = [bool]$KeepRunning
                InstallDependencies = [bool]$InstallDependencies
            }
        }
        'process' {
            # Explicit process is authorization. Never fall back to the legacy CLIP worker.
            $arguments = @('-B', (Join-Path $PSScriptRoot 'process_sample_library.py'), '--device', $Device)
            if ($Config) {
                $configPath = Resolve-ConfigPath $Config
                if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) {
                    Write-Host "[ERROR] Processing config not found: $configPath. No photos or models were read."
                    return 3
                }
                $arguments += @('--config', $configPath)
            }
            if ($Batch -gt 0) { $arguments += @('--batch', [string]$Batch) }
            if ($Limit -gt 0) { $arguments += @('--limit', [string]$Limit) }
            $runtime = Join-Path $Root 'data\ai-runtime\siglip\.venv\Scripts\python.exe'
            if ($PythonExe) { $runtime = Resolve-BootstrapPython -PythonExe $PythonExe }
            if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) {
                Write-Host '[ERROR] SigLIP runtime not ready. Finish the explicitly authorized runtime/model preparation first; preview remains available.'
                return 5
            }
            Push-Location $Root
            try { & $runtime @arguments | Out-Host; return $LASTEXITCODE } finally { Pop-Location }
        }
        'deploy' {
            # Push CODE only (backend/ + web/) to the deployment share, keeping
            # config/, data/, state/ and .env untouched. Uses rename-then-copy so a
            # dropped share can never leave the deployment without code.
            $shareRoot = $null
            if ($Output) { $shareRoot = Resolve-ConfigPath $Output }
            elseif ($env:STAR_ALBUM_DEPLOY_SHARE) { $shareRoot = $env:STAR_ALBUM_DEPLOY_SHARE }
            if (-not $shareRoot -or -not (Test-Path -LiteralPath $shareRoot -PathType Container)) {
                Write-Host '[ERROR] Select a reachable deployment share with -Output <path> or STAR_ALBUM_DEPLOY_SHARE.'
                return 3
            }
            # Stability pre-check: the share may drop mid-copy (NAS sleep / SMB loss).
            for ($probe = 1; $probe -le 3; $probe++) {
                try {
                    $null = Get-ChildItem -LiteralPath $shareRoot -ErrorAction Stop | Select-Object -First 1
                } catch {
                    Write-Host "[ERROR] Deployment share dropped during pre-check: $($_.Exception.Message)"
                    return 3
                }
                if ($probe -lt 3) { Start-Sleep -Milliseconds 400 }
            }
            $python = Get-ProjectPython -Root $Root -PythonExe $PythonExe
            $zip = Join-Path $Root ('exports\deploy-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.zip')
            Write-Host "[1/3] Building code package..." -ForegroundColor Cyan
            try {
                Invoke-PythonStep $python @('-B', (Join-Path $PSScriptRoot 'package-nas.py'), '--output', $zip)
            } catch {
                Write-Host "[ERROR] Packaging failed: $($_.Exception.Message)" -ForegroundColor Red
                return 1
            }
            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            $stage = Join-Path ([System.IO.Path]::GetTempPath()) ('deploy-' + $stamp)
            Write-Host "[2/3] Unpacking locally: $stage" -ForegroundColor Cyan
            try {
                Expand-Archive -LiteralPath $zip -DestinationPath $stage -Force
            } catch {
                Write-Host "[ERROR] Cannot unpack package: $($_.Exception.Message)" -ForegroundColor Red
                return 1
            }
            $inner = Join-Path $stage 'star-bum-nas'
            if (-not (Test-Path -LiteralPath (Join-Path $inner 'web'))) {
                Write-Host '[ERROR] Package layout unexpected (no web/).'
                Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
                return 1
            }
            Write-Host "[3/3] Replacing code at $shareRoot" -ForegroundColor Cyan
            $replaced = @()
            try {
                foreach ($name in @('backend', 'web')) {
                    $source = Join-Path $inner $name
                    if (-not (Test-Path -LiteralPath $source)) { continue }
                    $target = Join-Path $shareRoot $name
                    $previous = Join-Path $shareRoot ($name + '-prev-' + $stamp)
                    if (Test-Path -LiteralPath $target) {
                        Rename-Item -LiteralPath $target -NewName ($name + '-prev-' + $stamp) -ErrorAction Stop
                        $replaced += [pscustomobject]@{ Target = $target; Previous = $previous }
                    }
                    Copy-Item -LiteralPath $source -Destination $target -Recurse -Force -ErrorAction Stop
                }
                foreach ($file in @('compose.yaml')) {
                    $source = Join-Path $inner $file
                    if (Test-Path -LiteralPath $source) {
                        Copy-Item -LiteralPath $source -Destination (Join-Path $shareRoot $file) -Force -ErrorAction Stop
                        Copy-Item -LiteralPath $source -Destination (Join-Path $shareRoot 'docker-compose.yaml') -Force -ErrorAction Stop
                    }
                }
            } catch {
                Write-Host "[ERROR] Copy failed: $($_.Exception.Message)" -ForegroundColor Red
                foreach ($entry in $replaced) {
                    if ((Test-Path -LiteralPath $entry.Previous) -and -not (Test-Path -LiteralPath $entry.Target)) {
                        try { Rename-Item -LiteralPath $entry.Previous -NewName (Split-Path $entry.Target -Leaf) -ErrorAction Stop }
                        catch { Write-Host "        RESTORE FAILED: rename $($entry.Previous) manually" -ForegroundColor Red }
                    }
                }
                Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
                return 1
            }
            Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue
            # Keep only the newest code backup of each kind.
            foreach ($name in @('backend', 'web')) {
                Get-ChildItem -LiteralPath $shareRoot -Directory -Filter ($name + '-prev-*') -ErrorAction SilentlyContinue |
                    Sort-Object Name -Descending | Select-Object -Skip 1 | ForEach-Object {
                        Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
                    }
            }
            Write-Host '      Code replaced; config/, data/, state/ and .env untouched.' -ForegroundColor Green
            Write-Host "      Package kept at $zip"
            Write-Host '      On the NAS run: docker compose up -d --build'
            return 0
        }
        'update' {
            # One-shot refresh: incremental process -> export -> optional push to
            # the mounted NAS share. Never invents data; every step reports.
            $updateConfig = $SampleConfig
            if ($Config) { $updateConfig = Resolve-ConfigPath $Config }
            if (-not (Test-Path -LiteralPath $updateConfig -PathType Leaf)) {
                Write-Host "[ERROR] Config not found: $updateConfig"
                return 3
            }
            $raw = Get-Content -LiteralPath $updateConfig -Raw -Encoding UTF8 | ConvertFrom-Json
            $sourceRoot = $raw.source_root
            if ($sourceRoot -and -not (Test-Path -LiteralPath $sourceRoot)) {
                Write-Host "[ERROR] Photo source is offline: $sourceRoot. Reconnect the share, then retry. Nothing was changed."
                return 3
            }
            $runtime = Join-Path $Root 'data\ai-runtime\siglip\.venv\Scripts\python.exe'
            if ($PythonExe) { $runtime = Resolve-BootstrapPython -PythonExe $PythonExe }
            if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) {
                Write-Host '[ERROR] SigLIP runtime not ready; cannot process.'
                return 5
            }
            Write-Host "[1/3] Incremental processing: $updateConfig" -ForegroundColor Cyan
            $processArgs = @('-B', (Join-Path $PSScriptRoot 'process_sample_library.py'), '--device', $Device,
                             '--config', $updateConfig)
            if ($Batch -gt 0) { $processArgs += @('--batch', [string]$Batch) }
            if ($Limit -gt 0) { $processArgs += @('--limit', [string]$Limit) }
            Push-Location $Root
            try { & $runtime @processArgs | Out-Host; $code = $LASTEXITCODE } finally { Pop-Location }
            if ($code -ne 0) {
                # Exit 2 means partial: photos were committed but a per-file stage
                # logged an error (e.g. a video cover frame has no EXIF). The
                # snapshot is still usable, so continue and report it.
                if ($code -eq 2) {
                    Write-Host '[WARN] Processing reported partial errors; continuing with the committed snapshot.' -ForegroundColor Yellow
                } else {
                    Write-Host "[ERROR] Processing failed (exit $code); export and push skipped." -ForegroundColor Red
                    return $code
                }
            }

            $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
            $zip = Join-Path $Root "exports\star-album-private-library-$stamp.zip"
            Write-Host "[2/3] Exporting library snapshot: $zip" -ForegroundColor Cyan
            $python = Get-ProjectPython -Root $Root -PythonExe $PythonExe
            try {
                Invoke-PythonStep $python @('-B', (Join-Path $PSScriptRoot 'export-library.py'),
                    '--include-private-data', '--config', $updateConfig, '--output', $zip)
            } catch {
                Write-Host "[ERROR] Export failed: $($_.Exception.Message)" -ForegroundColor Red
                return 1
            }

            # Optional push: only when the deployment share is reachable.
            $share = $null
            if ($Output) { $share = Resolve-ConfigPath $Output }
            elseif ($env:STAR_ALBUM_DEPLOY_SHARE) { $share = $env:STAR_ALBUM_DEPLOY_SHARE }
            if (-not $share) {
                Write-Host '[3/3] Deployment share not reachable; skipping push.' -ForegroundColor Yellow
                Write-Host "      Copy data\library from $zip to the NAS manually, then refresh the browser."
                return 0
            }
            $target = Join-Path $share 'data\library'
            $parent = Join-Path $share 'data'
            $stateDir = Join-Path $share 'state'
            Write-Host "[3/3] Pushing to $target" -ForegroundColor Cyan

            # --- Growth-history guard -------------------------------------------------
            # Family edits live in state/growth.sqlite3 and are NEVER part of the
            # library export. Only data/library is replaced below. These checks make
            # that guarantee visible and abort the push if anything looks wrong.
            if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
                Write-Host "[ERROR] $parent is not a deployment directory (no data/). Push aborted; nothing was changed." -ForegroundColor Red
                return 3
            }
            # The share can drop mid-upload (NAS sleep, SMB session loss). Verify it is
            # stable BEFORE deleting anything, so a failure never leaves the
            # deployment without backend/web/data.
            $shareOk = $true
            for ($probe = 1; $probe -le 3; $probe++) {
                if (-not (Test-Path -LiteralPath $parent -PathType Container)) { $shareOk = $false; break }
                try {
                    $null = Get-ChildItem -LiteralPath $parent -ErrorAction Stop | Select-Object -First 1
                } catch { $shareOk = $false; break }
                if ($probe -lt 3) { Start-Sleep -Milliseconds 400 }
            }
            if (-not $shareOk) {
                Write-Host "[ERROR] Deployment share became unreachable: $share" -ForegroundColor Red
                Write-Host '        Nothing was deleted. Wake the NAS / reconnect the drive, then retry.'
                return 3
            }
            $growthDb = Join-Path $stateDir 'growth.sqlite3'
            if (-not (Test-Path -LiteralPath $stateDir -PathType Container)) {
                Write-Host "[WARN] No state/ directory at $stateDir. Growth records would be lost from the deployment." -ForegroundColor Yellow
                Write-Host '       Create it (or restore the backup) before pushing. Push aborted; nothing was changed.'
                return 3
            }
            $growthNotes = 'no growth.sqlite3 yet'
            $growthBefore = $null
            if (Test-Path -LiteralPath $growthDb -PathType Leaf) {
                # Compare event IDs/rows, not the whole-file hash: the API may add a
                # record at any moment, and a byte hash would look like data loss.
                $growthBefore = Get-GrowthFingerprint $growthDb $PythonExe
                $safety = Join-Path $Root ('.local-run\growth-backup-' + $stamp + '.sqlite3')
                New-Item -ItemType Directory -Path (Split-Path $safety -Parent) -Force | Out-Null
                Copy-Item -LiteralPath $growthDb -Destination $safety -Force
                $growthNotes = "growth events preserved: $($growthBefore); backup=$safety"
            }
            Write-Host "      Preserving: state/ (growth records, slideshow playlist)" -ForegroundColor Green

            $unpacked = Join-Path $parent ('unpack-' + $stamp)
            $stage = Join-Path $parent ('library-new-' + $stamp)
            $backup = Join-Path $parent ('library-old-' + $stamp)
            try {
                Expand-Archive -LiteralPath $zip -DestinationPath $unpacked -Force
                $inner = Join-Path $unpacked 'data\library'
                if (-not (Test-Path -LiteralPath $inner)) { $inner = Join-Path $unpacked 'library' }
                if (-not (Test-Path -LiteralPath $inner)) { throw 'export archive layout unexpected' }
                if (-not (Get-ChildItem -LiteralPath $inner -Force | Select-Object -First 1)) {
                    throw 'export archive contains an empty library'
                }
                # The export must never contain state/: refuse rather than drop files.
                if (Test-Path -LiteralPath (Join-Path $unpacked 'state')) {
                    throw 'export unexpectedly contains state/; refusing to push'
                }
                # Rename the extracted folder into place; no per-file copying.
                Move-Item -LiteralPath $inner -Destination $stage
                Remove-Item -LiteralPath $unpacked -Recurse -Force
            } catch {
                Write-Host "[ERROR] Could not stage the new library: $($_.Exception.Message)" -ForegroundColor Red
                Write-Host '        The running deployment was left untouched.'
                if (Test-Path -LiteralPath $unpacked) { Remove-Item -LiteralPath $unpacked -Recurse -Force -ErrorAction SilentlyContinue }
                if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
                return 1
            }
            # Swap in one move so the API never sees a half-copied library.
            # SMB denies rename while a handle is open (antivirus, explorer, an
            # in-flight request), so retry briefly before giving up.
            $swapped = $false
            for ($attempt = 1; $attempt -le 5; $attempt++) {
                try {
                    if (Test-Path -LiteralPath $target) {
                        Rename-Item -LiteralPath $target -NewName (Split-Path $backup -Leaf) -ErrorAction Stop
                    }
                    Rename-Item -LiteralPath $stage -NewName 'library' -ErrorAction Stop
                    $swapped = $true
                    break
                } catch {
                    $message = $_.Exception.Message
                    Write-Host "      swap attempt $attempt/5 failed: $message" -ForegroundColor Yellow
                    if (-not (Test-Path -LiteralPath $target) -and (Test-Path -LiteralPath $backup)) {
                        # Previous rename succeeded; put it back before retrying.
                        try { Rename-Item -LiteralPath $backup -NewName 'library' -ErrorAction Stop } catch { }
                    }
                    Start-Sleep -Seconds (2 * $attempt)
                }
            }
            if (-not $swapped) {
                Write-Host '[ERROR] Could not swap the new library into place after 5 attempts.' -ForegroundColor Red
                # Never leave the deployment without a data/library directory.
                if (-not (Test-Path -LiteralPath $target) -and (Test-Path -LiteralPath $backup)) {
                    try { Rename-Item -LiteralPath $backup -NewName 'library' -ErrorAction Stop; Write-Host '        Restored the previous library.' }
                    catch { Write-Host "        RESTORE FAILED - rename $backup to library manually." -ForegroundColor Red }
                }
                if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
                return 1
            }

            # Verify every previously saved growth event still exists after the swap.
            if ($growthBefore -and $growthBefore -ne 'unreadable') {
                $growthAfter = Get-GrowthFingerprint $growthDb $PythonExe
                if ($growthAfter -ne $growthBefore) {
                    Write-Host '[ERROR] Growth records differ after the push. Restore from the backup above.' -ForegroundColor Red
                    Write-Host "        before=$growthBefore"
                    Write-Host "        after =$growthAfter"
                    return 1
                }
                Write-Host '      Growth records verified unchanged.' -ForegroundColor Green
            }
            Write-Host "      Live data replaced. Previous copy kept at $backup"
            Write-Host "      $growthNotes"
            # Keep only the most recent library backup; older ones only waste space.
            $kept = @()
            $oldBackups = Get-ChildItem -LiteralPath $parent -Directory -Filter 'library-old-*' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending
            $index = 0
            foreach ($item in $oldBackups) {
                $index++
                if ($index -le 1) { $kept += $item.Name; continue }
                try {
                    Remove-Item -LiteralPath $item.FullName -Recurse -Force -ErrorAction Stop
                    Write-Host "      pruned old backup: $($item.Name)"
                } catch {
                    Write-Host "      could not prune $($item.Name) (in use); leaving it" -ForegroundColor Yellow
                }
            }
            # Growth record backups: keep the most recent five.
            $growthBackups = Get-ChildItem -LiteralPath (Join-Path $Root '.local-run') -Filter 'growth-backup-*.sqlite3' -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending
            $gi = 0
            foreach ($item in $growthBackups) {
                $gi++
                if ($gi -le 5) { continue }
                Remove-Item -LiteralPath $item.FullName -Force -ErrorAction SilentlyContinue
            }
            Write-Host '      Refresh the browser (Ctrl+F5). No container restart is required.'
            return 0
        }
        'stop' { return Invoke-ChildScript 'stop-local.ps1' @{} }
        { $_ -in @('status','index') } {
            $selected = $Config
            if (-not $selected -and $Action -eq 'status') {
                if (-not (Test-PreparedSampleLibrary)) {
                    Write-Host '[ERROR] Public sample library has not been processed yet. Run project.bat process explicitly, then preview locally.'
                    return 3
                }
                $selected = $SampleConfig
            }
            if (-not $selected -or -not (Test-Path -LiteralPath (Resolve-ConfigPath $selected) -PathType Leaf)) {
                Write-Host '[ERROR] No processed sample config yet. Run project.bat process explicitly, then preview locally. Advanced index requires -Config.'
                return 3
            }
            return Invoke-ChildScript 'process-library.ps1' @{
                Command = $Action; Config = (Resolve-ConfigPath $selected); PythonExe = $PythonExe
                Offline = [bool]$Offline; Limit = $Limit
            }
        }
        default {
            $exportConfig = $null
            if ($Action -eq 'library-export') {
                $exportConfig = $SampleConfig
                if ($Config) { $exportConfig = Resolve-ConfigPath $Config }
                elseif (-not (Test-PreparedSampleLibrary)) {
                    Write-Host '[ERROR] Public sample library has not been processed yet. Run process, preview and accept locally before exporting for NAS.'
                    return 3
                }
                if (-not (Test-Path -LiteralPath $exportConfig -PathType Leaf)) {
                    Write-Host '[ERROR] No processed sample library config yet. Run process, preview and accept locally before library-export/NAS.'
                    return 3
                }
            }
            $python = Get-ProjectPython -Root $Root -PythonExe $PythonExe
            if ($Action -eq 'check') {
                Push-Location $Root
                try {
                    & npm.cmd run typecheck | Out-Host
                    if ($LASTEXITCODE -ne 0) { return $LASTEXITCODE }
                } finally { Pop-Location }
                foreach ($name in @('check_structure.py','verify_experience_v11.py')) {
                    Invoke-PythonStep $python @('-B', (Join-Path $PSScriptRoot $name))
                }
                Invoke-PythonStep $python @('-B','-m','unittest','discover','-s','tests','-v') (Join-Path $Root 'apps\api')
                Invoke-PythonStep $python @('-B', (Join-Path $PSScriptRoot 'test-library-export.py'))
                return 0
            }
            $names = @{nas='package-nas.py'; source='export_source.py'; 'library-export'='export-library.py'}
            $arguments = @('-B', (Join-Path $PSScriptRoot $names[$Action]))
            if ($Output) {
                $arguments += @('--output', (Resolve-ConfigPath $Output))
            } elseif ($Action -eq 'source') {
                $arguments += @('--output', (Join-Path $Root ('exports\star-bum-source-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.zip')))
            }
            if ($Action -eq 'library-export') {
                $arguments += @('--include-private-data', '--config', $exportConfig)
            }
            Invoke-PythonStep $python $arguments
            return 0
        }
    }
}

try {
    if ($Command -ne 'menu') { exit (Invoke-Action $Command) }
    while ($true) {
        Write-Host ''
        Write-Host 'Star Album - local processing, local acceptance, then NAS' -ForegroundColor Cyan
        Write-Host '  1 Preview          2 Process public samples   3 Stop preview'
        Write-Host '  4 Library status   5 Build NAS code package   6 Export source'
        Write-Host '  7 Run checks       8 Export library (explicit data consent)'
        Write-Host '  9 Update album (process -> export -> push to NAS)'
        Write-Host '  D Deploy code only (backend/web; keeps data/state)'
        Write-Host '  H Help             0 Exit'
        $choice = Read-Host 'Select'
        if ($choice -eq '0' -or $null -eq $choice -or $choice -eq '') { exit 0 }
        if ($choice -eq '8') {
            Write-Host 'Library export includes photo derivatives and index, NOT a public source ZIP.' -ForegroundColor Yellow
            if ((Read-Host 'Type EXPORT to confirm') -cne 'EXPORT') { continue }
            $IncludePrivateData = $true
        }
        $commands = @{'1'='preview';'2'='process';'3'='stop';'4'='status';'5'='nas';'6'='source';'7'='check';'8'='library-export';'9'='update';'d'='deploy';'h'='help'}
        if (-not $commands.ContainsKey($choice)) { Write-Host 'Unknown selection.'; continue }
        $result = Invoke-Action $commands[$choice]
        $IncludePrivateData = $false
        Write-Host "Finished (exit $result)."
    }
} catch {
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
