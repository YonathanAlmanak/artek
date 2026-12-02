<#
.SYNOPSIS
    Arrête proprement le serveur Django d'ARTEC sans jamais arrêter PostgreSQL ni tuer un autre Python.
    - Vérifie le chemin d'exécution ET la ligne de commande avant tout arrêt.
    - Nettoie les fichiers PID périmés.
    - Ne touche jamais à un processus étranger occupant le port 8000.
    - Laisse PostgreSQL (artec_postgres) et ses volumes intacts et actifs.
#>

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeDir = Join-Path $ProjectRoot '.artec-runtime'
$PidFile = Join-Path $RuntimeDir 'artec.pid'
$LauncherLog = Join-Path $RuntimeDir 'launcher.log'
$VenvPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$PyvenvCfg = Join-Path $ProjectRoot '.venv\pyvenv.cfg'
$ManagePy = Join-Path $ProjectRoot 'manage.py'
$Port = 8000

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

try {
    $candidatePids = [System.Collections.Generic.HashSet[int]]::new()
    $hadStalePidFile = $false

    if (Test-Path $PidFile) {
        try {
            $data = Get-Content -Path $PidFile -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($data.listener_pid) { $null = $candidatePids.Add([int]$data.listener_pid) }
            if ($data.launcher_pid) { $null = $candidatePids.Add([int]$data.launcher_pid) }
        } catch {
            $hadStalePidFile = $true
        }
    }

    $portConn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    $foreignOnPort = $null
    if ($null -ne $portConn) {
        $portProc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $($portConn.OwningProcess)" -ErrorAction SilentlyContinue
        if (Test-IsArtecDjangoProcess $portProc) {
            $null = $candidatePids.Add([int]$portProc.ProcessId)
            if ($portProc.ParentProcessId) {
                $parentProc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $($portProc.ParentProcessId)" -ErrorAction SilentlyContinue
                if (Test-IsArtecDjangoProcess $parentProc) {
                    $null = $candidatePids.Add([int]$parentProc.ProcessId)
                }
            }
        } elseif ($null -ne $portProc) {
            $foreignOnPort = $portProc
        }
    }

    # Vérifier chaque PID candidat (chemin + ligne de commande stricts) et inclure les enfants ARTEC vérifiés
    $verifiedTargets = [System.Collections.Generic.List[object]]::new()
    $seenVerified = [System.Collections.Generic.HashSet[int]]::new()

    foreach ($pidToCheck in @($candidatePids)) {
        $proc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $pidToCheck" -ErrorAction SilentlyContinue
        if ($null -eq $proc) {
            $hadStalePidFile = $true
            continue
        }
        if (Test-IsArtecDjangoProcess $proc) {
            # Ajouter d'abord les enfants vérifiés (enfant Python qui écoute le port), puis le parent venv
            $children = Get-CimInstance -ClassName Win32_Process -Filter "ParentProcessId = $pidToCheck" -ErrorAction SilentlyContinue
            foreach ($child in $children) {
                if ((Test-IsArtecDjangoProcess $child) -and $seenVerified.Add([int]$child.ProcessId)) {
                    $verifiedTargets.Add($child)
                }
            }
            if ($seenVerified.Add([int]$proc.ProcessId)) {
                $verifiedTargets.Add($proc)
            }
        }
    }

    $stoppedCount = 0
    foreach ($target in $verifiedTargets) {
        $targetPid = [int]$target.ProcessId
        if ($null -ne (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) {
            Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
            Wait-Process -Id $targetPid -Timeout 5 -ErrorAction SilentlyContinue
            Write-Log "Processus ARTEC arrêté proprement (PID $targetPid)."
            $stoppedCount++
        }
    }

    if (Test-Path $PidFile) {
        Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    }

    if ($null -ne $foreignOnPort) {
        Write-Log "Le port $Port est utilisé par une autre application ($($foreignOnPort.Name), PID $($foreignOnPort.ProcessId)) qui n'est pas ARTEC. Aucun processus étranger n'a été arrêté." 'WARN'
    }

    if ($stoppedCount -gt 0) {
        Write-Log "ARTEC est maintenant fermé. PostgreSQL reste actif pour un prochain démarrage rapide."
    } elseif ($hadStalePidFile) {
        Write-Log "ARTEC était déjà fermé (fichier PID périmé nettoyé). PostgreSQL reste actif."
    } else {
        Write-Log "ARTEC était déjà fermé. PostgreSQL reste actif."
    }

    exit 0
} catch {
    Write-Log $_.Exception.Message 'ERROR'
    exit 1
}
