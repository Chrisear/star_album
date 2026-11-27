# Shared by Windows entry points. Dot-source; importing this file changes nothing.
function Get-PythonRuntimeInfo {
    param([Parameter(Mandatory = $true)][string]$PythonExe, [string[]]$LauncherArguments = @())
    try {
        $probe = @'
import json, sys
print(json.dumps(dict(executable=sys.executable, major=sys.version_info[0], minor=sys.version_info[1], prefix=sys.prefix, base_prefix=sys.base_prefix)))
'@
        $output = $probe | & $PythonExe @LauncherArguments '-' 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $output) { return $null }
        return (($output -join "`n") | ConvertFrom-Json)
    } catch { return $null }
}

function Test-SupportedPython {
    param([Parameter(Mandatory = $true)][string]$PythonExe)
    $info = Get-PythonRuntimeInfo -PythonExe $PythonExe
    return [bool]($info -and $info.major -eq 3 -and $info.minor -ge 10)
}

function Resolve-BootstrapPython {
    param([string]$PythonExe)
    if ($PythonExe) {
        $command = Get-Command $PythonExe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $command -or -not (Test-SupportedPython -PythonExe $command.Source)) {
            throw "-PythonExe must identify a working Python >=3.10 executable (not Python 3.6): $PythonExe"
        }
        return $command.Source
    }
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($launcher) {
        foreach ($version in @('-3', '-3.12', '-3.11', '-3.10')) {
            $info = Get-PythonRuntimeInfo -PythonExe $launcher.Source -LauncherArguments @($version)
            if ($info -and $info.major -eq 3 -and $info.minor -ge 10 -and (Test-Path -LiteralPath $info.executable -PathType Leaf)) {
                return $info.executable
            }
        }
    }
    $candidates = @()
    if ($env:LOCALAPPDATA) {
        foreach ($version in @('312', '311', '310')) {
            $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python$version\python.exe"
        }
    }
    $candidates += @(Get-Command python.exe, python3.exe -CommandType Application -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source })
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf) -and (Test-SupportedPython -PythonExe $candidate)) { return $candidate }
    }
    throw 'Python >=3.10 not found. Install Python with the Windows launcher, add it to PATH, or pass -PythonExe <path>.'
}

function Get-ProjectPython {
    param([Parameter(Mandatory = $true)][string]$Root, [string]$PythonExe)
    $venv = [System.IO.Path]::GetFullPath((Join-Path $Root 'apps\api\.venv'))
    $runtime = Join-Path $venv 'Scripts\python.exe'
    # Validate explicit input even when a project environment already exists.
    $bootstrap = $null
    if ($PythonExe) { $bootstrap = Resolve-BootstrapPython -PythonExe $PythonExe }
    if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) {
        if (Test-Path -LiteralPath $venv) {
            throw "Incomplete project environment: $venv. Rename it and rerun project.bat preview -InstallDependencies."
        }
        if (-not $bootstrap) { $bootstrap = Resolve-BootstrapPython }
        Write-Host "Creating project virtual environment from $bootstrap ..."
        & $bootstrap -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw "Cannot create project virtual environment: $venv" }
    }
    $info = Get-PythonRuntimeInfo -PythonExe $runtime
    if (-not $info -or $info.major -ne 3 -or $info.minor -lt 10 -or
        [System.IO.Path]::GetFullPath($info.prefix).TrimEnd('\') -ne $venv.TrimEnd('\') -or $info.prefix -eq $info.base_prefix) {
        throw "Invalid project .venv (Python >=3.10 required): $venv. Rename it and rerun project.bat preview -InstallDependencies."
    }
    if ($bootstrap) {
        $requested = Get-PythonRuntimeInfo -PythonExe $bootstrap
        if ($requested.major -ne $info.major -or $requested.minor -ne $info.minor) {
            throw "Existing project .venv uses Python $($info.major).$($info.minor), not requested $($requested.major).$($requested.minor). Rename $venv before recreating it."
        }
    }
    Write-Host "Project Python: $runtime ($($info.major).$($info.minor))"
    return $runtime
}
