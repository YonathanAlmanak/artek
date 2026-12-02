<#
.SYNOPSIS
    Démarre ARTEC localement sous Windows en un clic (Docker Desktop -> PostgreSQL -> Django -> Navigateur).
    - Idempotent : plusieurs lancements successifs ne créent jamais de second serveur Django.
    - Sûr : ne lance jamais de migrations, ne touche jamais aux volumes Docker et ne tue aucun processus étranger.
    - Aucun secret de .env n'est lu ni journalisé.
#>

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $ProjectRoot '.artec-runtime'
$PidFile = Join-Path $RuntimeDir 'artec.pid'
$StdoutLog = Join-Path $RuntimeDir 'server.stdout.log'
$StderrLog = Join-Path $RuntimeDir 'server.stderr.log'
$LauncherLog = Join-Path $RuntimeDir 'launcher.log'
$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$PyvenvCfg = Join-Path $ProjectRoot '.venv\pyvenv.cfg'
$ManagePy = Join-Path $ProjectRoot 'manage.py'
$EnvFile = Join-Path $ProjectRoot '.env'
$Port = 8000
$AppUrl = "http://127.0.0.1:$Port/connexion/"

New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null

function Write-Log {
    param([string]$Message, [string]$Level = 'INFO')
    $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') [$Level] $Message"
    Add-Content -Path $LauncherLog -Value $line -Encoding UTF8
    Write-Host "[ARTEC] $Message"
}

function Resolve-BasePythonExe {
    if (-not (Test-Path $PyvenvCfg)) { return $null }
    foreach ($line in (Get-Content -Path $PyvenvCfg -ErrorAction SilentlyContinue)) {
        if ($line -match '^\s*home\s*=\s*(.+?)\s*$') {
            $candidate = Join-Path $Matches[1].Trim() 'python.exe'
            if (Test-Path $candidate) { return [System.IO.Path]::GetFullPath($candidate) }
        }
    }
    return $null
}

$FullVenvPython = if (Test-Path $VenvPython) { [System.IO.Path]::GetFullPath($VenvPython) } else { $VenvPython }
$FullBasePython = Resolve-BasePythonExe
$FullManagePy = if (Test-Path $ManagePy) { [System.IO.Path]::GetFullPath($ManagePy) } else { $ManagePy }

function Test-IsArtecDjangoProcess {
    param([object]$CimProcess)
    if ($null -eq $CimProcess) { return $false }
    if ($CimProcess.Name -ine 'python.exe') { return $false }

    $exe = $CimProcess.ExecutablePath
    $cmd = $CimProcess.CommandLine
    if ([string]::IsNullOrWhiteSpace($exe) -or [string]::IsNullOrWhiteSpace($cmd)) { return $false }

    $exeMatches = ($exe -ieq $FullVenvPython) -or ($null -ne $FullBasePython -and $exe -ieq $FullBasePython)
    if (-not $exeMatches) { return $false }

    $hasManage = ($cmd.IndexOf($FullManagePy, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -or (
        ($cmd.IndexOf($ProjectRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0) -and
        ($cmd.IndexOf('manage.py', [System.StringComparison]::OrdinalIgnoreCase) -ge 0)
    )
    $hasRunserver = ($cmd -match '(?i)\brunserver\b') -and ($cmd -match "127\.0\.0\.1:$Port\b")
    return ($hasManage -and $hasRunserver)
}

function Get-PortListenerProcess {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $conn) { return $null }
    return Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $($conn.OwningProcess)" -ErrorAction SilentlyContinue
}

function Test-ArtecHttpReady {
    try {
        $resp = Invoke-WebRequest -Uri $AppUrl -UseBasicParsing -TimeoutSec 2 -MaximumRedirection 0
        return ($resp.StatusCode -eq 200 -or $resp.StatusCode -eq 302)
    } catch {
        return $false
    }
}

function Save-ArtecPidFile {
    param([int]$LauncherPid, [int]$ListenerPid)
    $payload = [ordered]@{
        launcher_pid = $LauncherPid
        listener_pid = $ListenerPid
        port         = $Port
        project_root = $ProjectRoot
        venv_python  = $FullVenvPython
        manage_py    = $FullManagePy
        started_at   = (Get-Date).ToString('o')
    }
    $payload | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8
}

function Clear-StalePidFileIfNeeded {
    if (-not (Test-Path $PidFile)) { return }
    try {
        $data = Get-Content -Path $PidFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $pids = @()
        if ($data.listener_pid) { $pids += [int]$data.listener_pid }
        if ($data.launcher_pid) { $pids += [int]$data.launcher_pid }
        foreach ($candidatePid in ($pids | Select-Object -Unique)) {
            $proc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $candidatePid" -ErrorAction SilentlyContinue
            if (Test-IsArtecDjangoProcess $proc) {
                return
            }
        }
        Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
        Write-Log "Fichier PID périmé détecté et nettoyé automatiquement."
    } catch {
        Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
        Write-Log "Fichier PID illisible nettoyé automatiquement." 'WARN'
    }
}

function Find-DockerDesktopExe {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\Docker Desktop.exe'),
        (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'),
        (Join-Path $env:LOCALAPPDATA 'Docker\Docker Desktop.exe')
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) { return $path }
    }
    return $null
}

function Invoke-NativeQuiet {
    param([string]$FilePath, [string[]]$ArgumentList)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $FilePath @ArgumentList 2>&1 | Out-String
        return [pscustomobject]@{ ExitCode = $LASTEXITCODE; Output = $output.Trim() }
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Ensure-DockerReady {
    Write-Log "[1/4] Vérification de Docker Desktop..."
    $info = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('info')
    if ($info.ExitCode -eq 0) {
        Write-Log "Docker Desktop est déjà opérationnel."
        return
    }

    Write-Log "Docker Desktop est arrêté. Démarrage automatique en cours (patientez quelques secondes)..."
    $dockerExe = Find-DockerDesktopExe
    if ($null -ne $dockerExe) {
        Start-Process -FilePath $dockerExe | Out-Null
    } else {
        $cliStart = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('desktop', 'start')
        if ($cliStart.ExitCode -ne 0) {
            throw "Docker Desktop est introuvable sur cet ordinateur. Veuillez ouvrir Docker Desktop manuellement puis relancer Ouvrir ARTEC."
        }
    }

    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $deadline) {
        $probe = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('info')
        if ($probe.ExitCode -eq 0) {
            Write-Log "Docker Desktop est maintenant opérationnel."
            return
        }
        Start-Sleep -Seconds 2
    }
    throw "Docker Desktop ne répond pas après 120 secondes. Vérifiez Docker Desktop puis réessayez."
}

function Ensure-PostgresHealthy {
    Write-Log "[2/4] Vérification de la base de données PostgreSQL (artec_postgres)..."
    $inspect = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('inspect', '--format', '{{.State.Health.Status}}', 'artec_postgres')
    if ($inspect.ExitCode -eq 0 -and $inspect.Output -eq 'healthy') {
        Write-Log "PostgreSQL (artec_postgres) est déjà actif et sain."
        return
    }

    Push-Location $ProjectRoot
    try {
        Write-Log "Démarrage du service PostgreSQL via docker compose up -d postgres..."
        $up = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('compose', 'up', '-d', 'postgres')
        if ($up.ExitCode -ne 0) {
            throw "Impossible de démarrer le conteneur PostgreSQL (docker compose up -d postgres a échoué)."
        }
    } finally {
        Pop-Location
    }

    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline) {
        $probe = Invoke-NativeQuiet -FilePath 'docker' -ArgumentList @('inspect', '--format', '{{.State.Health.Status}}', 'artec_postgres')
        if ($probe.ExitCode -eq 0 -and $probe.Output -eq 'healthy') {
            Write-Log "PostgreSQL (artec_postgres) est prêt (healthy)."
            return
        }
        Start-Sleep -Seconds 1
    }
    throw "PostgreSQL (artec_postgres) n'est pas devenu prêt dans le délai imparti (60 s)."
}

function Open-ArtecBrowser {
    Write-Log "[4/4] Ouverture du navigateur sur $AppUrl"
    if ($env:ARTEC_NO_BROWSER -ne '1') {
        Start-Process -FilePath $AppUrl | Out-Null
    }
}

# Mutex local pour rendre deux doubles-clics simultanés strictement séquentiels et idempotents
$mutex = [System.Threading.Mutex]::new($false, 'Local\ARTEC_Windows_Launcher_Mutex')
$mutexAcquired = $false

try {
    $mutexAcquired = $mutex.WaitOne([TimeSpan]::FromSeconds(30))
    if (-not $mutexAcquired) {
        Write-Log "Un autre démarrage d'ARTEC est déjà en cours. Réessayez dans un instant." 'WARN'
        exit 1
    }

    if (-not (Test-Path $FullVenvPython)) {
        throw "Environnement Python (.venv) introuvable : $FullVenvPython"
    }
    if (-not (Test-Path $FullManagePy)) {
        throw "Fichier manage.py introuvable : $FullManagePy"
    }
    if (-not (Test-Path $EnvFile)) {
        throw "Fichier de configuration local .env manquant dans $ProjectRoot"
    }

    Clear-StalePidFileIfNeeded
    Ensure-DockerReady
    Ensure-PostgresHealthy

    Write-Log "[3/4] Vérification du serveur ARTEC sur le port $Port..."
    $existingListener = Get-PortListenerProcess
    if ($null -ne $existingListener) {
        if (Test-IsArtecDjangoProcess $existingListener) {
            $parentId = [int]$existingListener.ParentProcessId
            $parentProc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $parentId" -ErrorAction SilentlyContinue
            $launcherPid = if (Test-IsArtecDjangoProcess $parentProc) { $parentId } else { [int]$existingListener.ProcessId }
            Save-ArtecPidFile -LauncherPid $launcherPid -ListenerPid ([int]$existingListener.ProcessId)
            Write-Log "ARTEC fonctionne déjà (PID $($existingListener.ProcessId)). Aucun doublon lancé."
            Open-ArtecBrowser
            Write-Log "ARTEC est prêt !"
            exit 0
        }

        Write-Log "CONFLIT DE PORT : Le port $Port est déjà utilisé par une autre application ($($existingListener.Name), PID $($existingListener.ProcessId))." 'ERROR'
        Write-Log "ARTEC n'a pas touché à cette application. Fermez-la puis relancez Ouvrir ARTEC." 'ERROR'
        exit 2
    }

    # Lancement propre de Django en arrière-plan (UseShellExecute = true, sans héritage de handles/pipes)
    Write-Log "Démarrage du serveur Django ARTEC..."
    $cmdArgs = "/d /c `"`"$FullVenvPython`" `"$FullManagePy`" runserver 127.0.0.1:$Port --noreload > `"$StdoutLog`" 2> `"$StderrLog`" < NUL`""
    $launcherProc = Start-Process `
        -FilePath 'cmd.exe' `
        -ArgumentList $cmdArgs `
        -WorkingDirectory $ProjectRoot `
        -WindowStyle Hidden `
        -PassThru

    $deadline = (Get-Date).AddSeconds(30)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        if ($launcherProc.HasExited) {
            throw "Le serveur Django s'est arrêté prématurément (code $($launcherProc.ExitCode)). Consultez .artec-runtime\server.stderr.log."
        }
        if (Test-ArtecHttpReady) {
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $ready) {
        # Nettoyage du démarrage interrompu si notre processus tourne encore
        try {
            $portFallback = Get-PortListenerProcess
            if ($null -ne $portFallback -and (Test-IsArtecDjangoProcess $portFallback)) {
                Stop-Process -Id $portFallback.ProcessId -Force -ErrorAction SilentlyContinue
            }
            if (-not $launcherProc.HasExited) {
                Stop-Process -Id $launcherProc.Id -Force -ErrorAction SilentlyContinue
            }
        } catch {}
        throw "ARTEC n'a pas répondu sur $AppUrl après 30 secondes. Consultez .artec-runtime\server.stderr.log."
    }

    $listenerProc = Get-PortListenerProcess
    if ($null -ne $listenerProc -and (Test-IsArtecDjangoProcess $listenerProc)) {
        $listenerPid = [int]$listenerProc.ProcessId
        $parentId = [int]$listenerProc.ParentProcessId
        $parentProc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $parentId" -ErrorAction SilentlyContinue
        $venvLauncherPid = if (Test-IsArtecDjangoProcess $parentProc) { $parentId } else { $listenerPid }
    } else {
        $listenerPid = [int]$launcherProc.Id
        $venvLauncherPid = [int]$launcherProc.Id
    }
    Save-ArtecPidFile -LauncherPid $venvLauncherPid -ListenerPid $listenerPid
    Write-Log "Serveur ARTEC prêt (PID $listenerPid)."

    Open-ArtecBrowser
    Write-Log "ARTEC est prêt ! Vous pouvez utiliser l'application dans votre navigateur."
    exit 0
} catch {
    Write-Log $_.Exception.Message 'ERROR'
    exit 1
} finally {
    if ($mutexAcquired) {
        try { $mutex.ReleaseMutex() } catch {}
    }
    $mutex.Dispose()
}
