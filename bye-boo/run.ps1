# Bye Boo launcher (started by start-byeboo.bat).
# 1. Checks GitHub for a newer Bye Boo and updates this folder (keeps .env, data, output, logs, .venv).
# 2. Installs or refreshes what Bye Boo needs, the first time and whenever requirements change.
# 3. Starts Bye Boo at http://127.0.0.1:8765
# If the update check fails (no internet, GitHub down), it starts the version you already have.

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $here
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
$repo = "Spenc13/Spenc13.github.io"
$versionFile = Join-Path $here ".version"
$readyFile = Join-Path $here ".venv\.byeboo-ready"
$python = Join-Path $here ".venv\Scripts\python.exe"
$script:needInstall = $false

function Get-ReqHash {
    if (Test-Path "requirements.txt") { return (Get-FileHash "requirements.txt").Hash }
    return ""
}

function Update-ByeBoo {
    try {
        $commits = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/commits?sha=main&path=bye-boo&per_page=1" `
            -Headers @{ "User-Agent" = "byeboo-updater" } -TimeoutSec 20
        $latest = $commits[0].sha
    } catch {
        Write-Host "Couldn't check for updates (no internet?). Starting the version you have."
        return
    }
    $current = ""
    if (Test-Path $versionFile) { $current = (Get-Content $versionFile -Raw).Trim() }
    if ($current -eq $latest) { Write-Host "Bye Boo is up to date."; return }

    Write-Host "A new version of Bye Boo is available. Downloading..."
    $tmp = Join-Path $env:TEMP ("byeboo-update-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        $zip = Join-Path $tmp "main.zip"
        Invoke-WebRequest -Uri "https://github.com/$repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing -TimeoutSec 600
        Expand-Archive -Path $zip -DestinationPath $tmp -Force
        $root = Get-ChildItem -Path $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName "bye-boo\byeboo") } | Select-Object -First 1
        if (-not $root) { throw "the download did not contain the bye-boo folder" }
        $src = Join-Path $root.FullName "bye-boo"
        $before = Get-ReqHash
        # Copy new files over this folder. Never touches your settings or saved data.
        robocopy $src $here /E /XF .env .version start-byeboo.bat /XD .venv data output logs /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "copying the new files failed (robocopy code $LASTEXITCODE)" }
        $global:LASTEXITCODE = 0
        Set-Content -Path $versionFile -Value $latest
        if ((Get-ReqHash) -ne $before) { $script:needInstall = $true }
        Write-Host "Updated to the latest version."
    } catch {
        Write-Host "Update failed: $($_.Exception.Message)"
        Write-Host "Starting the version you have."
    } finally {
        Remove-Item -Path $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Stop-WithMessage($msg) {
    Write-Host ""
    Write-Host $msg
    exit 1
}

Update-ByeBoo

# ---- install what Bye Boo needs (first run, or when requirements changed) ----
if (-not (Test-Path $readyFile) -or $script:needInstall) {
    if (-not (Test-Path $python)) {
        if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
            Stop-WithMessage "Python is not installed. Get it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run Bye Boo again."
        }
        Write-Host "Setting up Bye Boo for the first time (a few minutes)..."
        & py -m venv .venv
        if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Setup failed while creating the Python environment." }
    } else {
        Write-Host "Installing updates to Bye Boo's components..."
    }
    & $python -m pip install --upgrade pip --quiet
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Setup failed while installing packages - see the messages above." }
    & $python -m playwright install chromium
    if ($LASTEXITCODE -ne 0) { Stop-WithMessage "Setup failed while installing the browser - see the messages above." }
    Set-Content -Path $readyFile -Value "ok"
}

# ---- settings file ----
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host ""
    Write-Host "Created .env - fill in your keys and sheet ID, save it, then start Bye Boo again."
    Start-Process notepad.exe -ArgumentList (Join-Path $here ".env")
    Read-Host "Press Enter to close"
    exit 0
}

Write-Host ""
Write-Host "Starting Bye Boo at http://127.0.0.1:8765  (close this window to stop)"
& $python -m byeboo ui
