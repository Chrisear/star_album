$ErrorActionPreference = 'Stop'
$Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')

function Is-CoreEngineService($Process) {
    if (-not $Process.CommandLine) { return $false }
    if ($Process.Name -notin @('python.exe', 'node.exe')) { return $false }

    $commandLine = [string]$Process.CommandLine
    $normalized = $commandLine.Replace('/', '\')
    # Require a path boundary: start_bum-copy is not this project.
    if ($normalized.IndexOf($Root + '\', [System.StringComparison]::OrdinalIgnoreCase) -lt 0) {
        return $false
    }

    $isApi = $normalized.IndexOf('uvicorn app.main:app', [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    $isWeb = $normalized.IndexOf('\vite\bin\vite.js', [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    return ($isApi -or $isWeb)
}

function Get-CoreEngineServices {
    @(Get-CimInstance Win32_Process | Where-Object { Is-CoreEngineService $_ })
}

try {
    $services = Get-CoreEngineServices
    if (-not $services -or $services.Count -eq 0) {
        Write-Host 'No Core Engine API/Vite service is running for this project directory.' -ForegroundColor Green
        exit 0
    }

    $ids = @{}
    foreach ($service in $services) { $ids[[int]$service.ProcessId] = $true }

    $roots = @($services | Where-Object { -not $ids.ContainsKey([int]$_.ParentProcessId) })
    if ($roots.Count -eq 0) { $roots = $services }

    foreach ($service in $roots) {
        Write-Host "Stopping PID $($service.ProcessId): $($service.Name)"
        & taskkill.exe /PID $service.ProcessId /T /F | Out-Null
    }

    Start-Sleep -Milliseconds 500
    $remaining = Get-CoreEngineServices
    if ($remaining.Count -gt 0) {
        $remainingIds = ($remaining | ForEach-Object { $_.ProcessId }) -join ', '
        throw "Core Engine service cleanup incomplete. Remaining PID(s): $remainingIds"
    }

    Write-Host 'Core Engine local services stopped successfully.' -ForegroundColor Green
    exit 0
} catch {
    Write-Host "[ERROR] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
