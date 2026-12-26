param([switch]$NoBrowser, [switch]$Llm)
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

$keepBackend = 0
$startupStarted = $false
try {
    $pythonCandidates = @(
        (Join-Path $projectRoot ".venv\Scripts\python.exe"),
        "D:\UpperAnicutForecastEnv\Scripts\python.exe"
    )
    $python = $null
    foreach ($candidate in $pythonCandidates) {
        if (Test-Path -LiteralPath $candidate) {
            & $candidate -c "import importlib.util, sys; sys.exit(1) if not importlib.util.find_spec('dotenv') else None; import numpy, sklearn, torch, requests" 2>$null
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
            & $launcher.Source -3 -m venv (Join-Path $projectRoot ".venv")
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
        & $python -c "import numpy, sklearn, torch, requests, dotenv"
        if ($LASTEXITCODE -ne 0) {
            throw "The Python environment still cannot import the required backend dependencies."
        }
    }
    Write-Output "Backend Python: $python"
    & $python (Join-Path $projectRoot "src\llm_env.py")
    $keyAvailable = $LASTEXITCODE -eq 0

    # A manually launched API can have a shell-only key unavailable to this
    # launcher. Match both the command and the local SQLite session before reuse.
    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8766 -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)"
        if ($owner.CommandLine -match '-m src\.river_api .*--port 8766\b') {
            $database = Join-Path $projectRoot 'outputs\simulated_live\exercise.sqlite'
            if (Test-Path -LiteralPath $database) {
                $session = & $python -c "import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute('SELECT session FROM events ORDER BY rowid DESC LIMIT 1').fetchone()[0])" $database
                $active = Invoke-RestMethod 'http://127.0.0.1:8766/exercise' -TimeoutSec 10
                if ($session -and $session -eq $active.exercise.id) {
                    if (-not $keyAvailable -and $owner.CommandLine -match '--llm\b' -and
                        $active.exercise.review.status -notin @('NOT_CONFIGURED','DISABLED')) {
                        $keepBackend = $owner.ProcessId
                        Write-Output "Reusing this project's running Groq API. Save the key in .env for independent restarts."
                    } elseif ($owner.CommandLine -notmatch [regex]::Escape($projectRoot + "\")) {
                        Stop-Process -Id $owner.ProcessId -Force
                    }
                }
            }
        }
    }
    $startupStarted = $true
    & (Join-Path $projectRoot "stop_project.ps1") -KeepBackend $keepBackend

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
        if ($port -eq 8766 -and $keepBackend) { continue }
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
    if ($Llm -or $keyAvailable) { $backendArgs += ' --llm' }
    if ($keyAvailable) {
        Write-Output "Groq reviews enabled. Authentication is checked at review time."
    } elseif (-not $keepBackend) {
        Write-Warning "Groq key missing. Set FLOOD_LLM_API_KEY in the project root .env and restart. Monitoring remains available."
    }
    if ($keepBackend) {
        $backend = Get-Process -Id $keepBackend
    } else {
        $backend = Start-Process -FilePath $python -ArgumentList $backendArgs `
            -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput $backendOut -RedirectStandardError $backendErr
        Set-Content -LiteralPath $backendPidFile -Value $backend.Id -Encoding ASCII
    }

    $backendReady = $false
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($backend.HasExited) {
            throw "Backend exited during startup. Check $backendErr"
        }
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:8766/health" -TimeoutSec 2
            $root = Invoke-RestMethod -Uri "http://127.0.0.1:8766/" -TimeoutSec 2
            if ($health.status -eq "ok" -and $health.schema_version -eq "1.0" -and
                $health.monitoring.scheduler_status -eq "RUNNING" -and
                ($root.endpoints -join "`n") -match "/dashboard/historical-forecast") {
                $backendReady = $true
                break
            }
        } catch {
            Start-Sleep -Seconds 1
        }
    }
    if (-not $backendReady) {
        throw "The updated backend did not pass API, monitoring-scheduler and historical-route checks within 60 seconds."
    }
    Write-Output "Backend healthy at http://127.0.0.1:8766"

    $frontendArgs = '"' + $viteEntry + '" --host 127.0.0.1 --port 5173 --force'
    $previousProxy = $env:API_PROXY_TARGET
    $previousKey = $env:FLOOD_LLM_API_KEY
    try {
        $env:API_PROXY_TARGET = "http://127.0.0.1:8766"
        $env:FLOOD_LLM_API_KEY = $null
        $frontend = Start-Process -FilePath $node.Source -ArgumentList $frontendArgs `
            -WorkingDirectory $frontendRoot -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput $frontendOut -RedirectStandardError $frontendErr
    } finally {
        $env:API_PROXY_TARGET = $previousProxy
        $env:FLOOD_LLM_API_KEY = $previousKey
    }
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

    $dashboardUrl = "http://127.0.0.1:5173"
    $proxyHealth = Invoke-RestMethod -Uri "$dashboardUrl/api/health" -TimeoutSec 10
    if ($proxyHealth.status -ne "ok" -or $proxyHealth.schema_version -ne $health.schema_version) {
        throw "The frontend proxy did not reach the local flood API on port 8766."
    }
    Write-Output "Dashboard ready: $dashboardUrl"
    if (-not $NoBrowser) { Start-Process $dashboardUrl }
} catch {
    Write-Warning $_
    if ($startupStarted) { & (Join-Path $projectRoot "stop_project.ps1") -KeepBackend $keepBackend }
    throw
}
