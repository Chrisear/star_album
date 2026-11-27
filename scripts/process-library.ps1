<#
Local-only AI worker. No automatic dependency installation/model download.
Examples:
  .\scripts\process-library.ps1 -Command status -Config .\library.config.json
  .\scripts\process-library.ps1 -Command setup
  .\scripts\process-library.ps1 -Command download-model -Config .\library.config.json
  .\scripts\process-library.ps1 -Command run -Offline -Config .\library.config.json
-PythonExe selects an explicit environment; otherwise use apps/api/.venv.
Exit codes: 0 success; 1 runtime/install error; 2 arguments/partial scan;
3 config; 4 writer busy; 5 incompatible schema; 130 interrupted.
#>
[CmdletBinding()]
param(
    [ValidateSet('setup','run','index','embed','cluster','status','download-model')]
    [string]$Command = 'status',
    [switch]$InstallDependencies,
    [switch]$DownloadModel,
    [switch]$Offline,
    [int]$Limit = 0,
    [string]$Config = '',
    [string]$PythonExe = ''
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$ApiDirectory = Join-Path $ProjectRoot 'apps\api'
. (Join-Path $PSScriptRoot 'python-runtime.ps1')
try {
    if (($DownloadModel -and $Command -ne 'setup') -or
        ($Command -eq 'status' -and $InstallDependencies) -or
        ($Limit -ne 0 -and $Command -notin @('index','run'))) {
        Write-Host '[ERROR] -DownloadModel requires setup; status cannot install; -Limit requires run/index.'
        exit 2
    }
    if ($PythonExe) {
        # Explicit environment is used as-is; no hidden fallback to another project.
        $WorkerPython = Resolve-BootstrapPython -PythonExe $PythonExe
    } elseif ($Command -eq 'setup') {
        $WorkerPython = Get-ProjectPython -Root $ProjectRoot
    } else {
        $WorkerPython = Join-Path $ApiDirectory '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $WorkerPython -PathType Leaf) -or
            -not (Test-SupportedPython -PythonExe $WorkerPython)) {
            throw 'Create this project apps/api/.venv with project.bat demo, or pass -PythonExe <Python >=3.10>.'
        }
    }
    if ($Command -eq 'setup' -or $InstallDependencies) {
        & $WorkerPython -m pip install 'torch>=2.6,<3' --index-url https://download.pytorch.org/whl/cpu --timeout 120 --retries 5 --disable-pip-version-check
        if ($LASTEXITCODE -ne 0) { throw 'CPU PyTorch installation failed.' }
        & $WorkerPython -m pip install -r (Join-Path $ApiDirectory 'requirements-library.txt') --timeout 120 --retries 5 --disable-pip-version-check
        if ($LASTEXITCODE -ne 0) { throw 'Photo AI dependency installation failed.' }
        if ($Command -eq 'setup' -and -not $DownloadModel) {
            Write-Host 'Dependencies installed. No model was downloaded and no photos were read.'
            Write-Host 'To explicitly download the pinned model: process-library.ps1 -Command download-model -Config <config.json>'
            exit 0
        }
        if ($Command -eq 'setup') { $Command = 'download-model' }
    }
    $WorkerArguments = @('-B','-m','app.library.cli',$Command)
    if ($Config) { $WorkerArguments += @('--config', [System.IO.Path]::GetFullPath($Config)) }
    if ($Offline) { $WorkerArguments += '--offline' }
    if ($Limit -ne 0) { $WorkerArguments += @('--limit', [string]$Limit) }
    Push-Location $ApiDirectory
    try {
        & $WorkerPython @WorkerArguments
        $WorkerExitCode = $LASTEXITCODE
    } finally { Pop-Location }
    exit $WorkerExitCode
} catch {
    Write-Host "[ERROR] $_" -ForegroundColor Red
    exit 1
}
