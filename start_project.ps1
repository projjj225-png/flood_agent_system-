param([switch]$NoBrowser)
$env:OPENBLAS_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "2"
$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path.TrimEnd("\")
$frontendRoot = Join-Path $projectRoot "frontend"
$requirements = Join-Path $projectRoot "requirements.txt"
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
New-Item -ItemType Directory -Force -Path $runtimeDirectory | Out-Null

try {
    & (Join-Path $projectRoot "stop_project.ps1")

    $pythonCandidates = @(
        "D:\UpperAnicutForecastEnv\Scripts\python.exe",
        (Join-Path $projectRoot ".venv\Scripts\python.exe")
    )
    $python = $null
    foreach ($candidate in $pythonCandidates) {
        if (Test-Path -LiteralPath $candidate) {
            & $candidate -c "import numpy, sklearn, torch, requests" 2>$null
            if ($LASTEXITCODE -eq 0) {
                $python = $candidate
                break
            }
        }
    }

    if (-not $python) {
        $python = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if (-not $python) {
            $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
            if (-not $launcher) {
                throw "Python and a project virtual environment were not found."
            }
            & $launcher.Source -3.14 -m venv (Join-Path $projectRoot ".venv")
            if ($LASTEXITCODE -ne 0) {
                throw "Could not create the project virtual environment."
            }
            $python = Join-Path $projectRoot ".venv\Scripts\python.exe"
        }

        Write-Output "Installing missing backend requirements into $python"
        & $python -m pip install -r $requirements
        if ($LASTEXITCODE -ne 0) {
            throw "Backend dependency installation failed."
        }
        & $python -c "import numpy, sklearn, torch, requests"
        if ($LASTEXITCODE -ne 0) {
            throw "The Python environment still cannot import the required backend dependencies."
        }
    }
    Write-Output "Backend Python: $python"

    $node = Get-Command node.exe -ErrorAction Stop
    if (-not (Test-Path -LiteralPath $viteEntry) -or
        -not (Test-Path -LiteralPath (Join-Path $frontendRoot "node_modules\react\package.json"))) {
        $npm = Get-Command npm.cmd -ErrorAction Stop
        Push-Location $frontendRoot
        try {
            & $npm.Source ci
            if ($LASTEXITCODE -ne 0) {
                throw "Frontend dependency installation failed."
            }
        } finally {
            Pop-Location
        }
    }
    if (-not (Test-Path -LiteralPath $viteEntry)) {
        throw "Vite was not found after checking frontend dependencies."
    }

    foreach ($port in 5173, 8766) {
        $listener = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
        if ($listener) {
            throw "Port $port is still occupied by PID $($listener[0].OwningProcess). No unrelated process was stopped."
        }
    }

    $backendOut = Join-Path $runtimeDirectory "backend.log"
    $backendErr = Join-Path $runtimeDirectory "backend-error.log"
    $frontendOut = Join-Path $runtimeDirectory "frontend.log"
    $frontendErr = Join-Path $runtimeDirectory "frontend-error.log"
    $backendPidFile = Join-Path $runtimeDirectory "backend.pid"
    $frontendPidFile = Join-Path $runtimeDirectory "frontend.pid"
    $config = Join-Path $projectRoot "config\river_agent.json"
    $stateFile = Join-Path $projectRoot "outputs\state\real_state.json"
    $backendArgs = '-m src.river_api --host 127.0.0.1 --port 8766 --config "' +
        $config + '" --state-file "' + $stateFile + '"'
    $backend = Start-Process -FilePath $python -ArgumentList $backendArgs `
        -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr
    Set-Content -LiteralPath $backendPidFile -Value $backend.Id -Encoding ASCII

    $backendReady = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($backend.HasExited) {
            throw "Backend exited during startup. Check $backendErr"
        }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8766/health" -TimeoutSec 2
            $root = Invoke-RestMethod -Uri "http://127.0.0.1:8766/" -TimeoutSec 2
            if ($health.status -eq "ok" -and $health.schema_version -eq "1.0" -and
                ($root.endpoints -join "`n") -match "/dashboard/historical-forecast") {
                $backendReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $backendReady) {
        throw "The updated backend did not pass health and historical-route checks within 60 seconds."
    }
    Write-Output "Updated backend healthy at http://127.0.0.1:8766"

    $frontendArgs = '"' + $viteEntry + '" --host 127.0.0.1 --port 5173 --force'
    $frontend = Start-Process -FilePath $node.Source -ArgumentList $frontendArgs `
        -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $frontendOut -RedirectStandardError $frontendErr
    Set-Content -LiteralPath $frontendPidFile -Value $frontend.Id -Encoding ASCII

    $frontendReady = $false
    for ($attempt = 0; $attempt -lt 45; $attempt++) {
        if ($frontend.HasExited) {
            throw "Frontend exited during startup. Check $frontendErr"
        }
        try {
            $page = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:5173/" -TimeoutSec 2
            if ($page.StatusCode -eq 200 -and $page.Content -match 'Cauvery Flood Dashboard') {
                $frontendReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $frontendReady) {
        throw "Vite did not serve the dashboard within 45 seconds."
    }

    $dashboardUrl = "http://localhost:5173"
    Write-Output "Dashboard ready: $dashboardUrl"
    if (-not $NoBrowser) { Start-Process $dashboardUrl }
} catch {
    Write-Warning $_
    & (Join-Path $projectRoot "stop_project.ps1")
    throw
}
