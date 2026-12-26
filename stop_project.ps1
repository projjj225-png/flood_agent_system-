param([int]$KeepBackend = 0)
$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path.TrimEnd("\")
$frontendRoot = Join-Path $projectRoot "frontend"
$viteEntry = Join-Path $frontendRoot "node_modules\vite\bin\vite.js"
$runtimeBase = Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "CauveryFloodProject"
$hasher = [System.Security.Cryptography.SHA256]::Create()
try {
    $rootHash = [BitConverter]::ToString(
        $hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($projectRoot))
    ).Replace("-", "").Substring(0, 12)
} finally {
    $hasher.Dispose()
}
$runtimeDirectory = Join-Path $runtimeBase $rootHash

foreach ($service in "frontend", "backend") {
    if ($service -eq "backend" -and $KeepBackend) { continue }
    $pidFile = Join-Path $runtimeDirectory "$service.pid"
    if (-not (Test-Path -LiteralPath $pidFile)) {
        continue
    }

    $serverPid = 0
    $pidText = (Get-Content -LiteralPath $pidFile -Raw).Trim()
    if ([int]::TryParse($pidText, [ref]$serverPid)) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $serverPid" `
            -ErrorAction SilentlyContinue
        if ($process) {
            $commandLine = $process.CommandLine
            if ($service -eq "frontend") {
                $owned = $commandLine -match [regex]::Escape($viteEntry) -and
                    $commandLine -match "--port 5173"
            } else {
                $config = Join-Path $projectRoot "config\river_agent.json"
                $owned = $commandLine -match [regex]::Escape($config) -and
                    $commandLine -match "src\.river_api" -and
                    $commandLine -match "--port 8766"
            }

            if ($owned) {
                Stop-Process -Id $serverPid -Force
                Write-Output "Stopped this project's $service server (PID $serverPid)."
            } else {
                Write-Warning "PID $serverPid no longer matches this project's $service command; it was left running."
            }
        }
    }
    Remove-Item -LiteralPath $pidFile -Force
}

# Handle direct launches from this exact workspace, including npm's .bin path.
foreach ($port in 5173, 8766) {
    foreach ($listener in Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        if ($port -eq 8766 -and $listener.OwningProcess -eq $KeepBackend) { continue }
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)"
        $line = $proc.CommandLine
        if ($line -match [regex]::Escape($projectRoot + "\") -and
            (($port -eq 5173 -and $line -match 'vite\.js.*--port 5173\b') -or
             ($port -eq 8766 -and $line -match '-m src\.river_api .*--port 8766\b'))) {
            Stop-Process -Id $proc.ProcessId -Force
        }
    }
}
$remaining = @()
foreach ($port in 5173, 8766) {
    $listeners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($listener in $listeners) {
        if ($port -eq 8766 -and $listener.OwningProcess -eq $KeepBackend) { continue }
        $remaining += "Port $port is still occupied by PID $($listener.OwningProcess); it was not stopped because it is not tracked as this project's server."
    }
}
if ($remaining.Count -gt 0) {
    throw ($remaining -join "`n")
}
if (-not $KeepBackend) { Write-Output "Project frontend/backend ports 5173 and 8766 are available." }
