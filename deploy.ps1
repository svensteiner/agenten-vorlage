# deploy.ps1 — Agent-Vorlage Installation & Validierung (Windows)
#
# Verwendung:
#   .\deploy.ps1              # Standard-Deployment
#   .\deploy.ps1 -DryRun      # Nur Validierung, kein Start
#   .\deploy.ps1 -SkipCheck   # Ohne check.py (nicht empfohlen)

param(
    [switch]$DryRun,
    [switch]$SkipCheck
)

$ErrorActionPreference = "Stop"

function Step  { Write-Host "==> $args" -ForegroundColor Cyan }
function Ok    { Write-Host "  [OK] $args" -ForegroundColor Green }
function Warn  { Write-Host "  [!!] $args" -ForegroundColor Yellow }
function Fail  { Write-Host "  [X]  $args" -ForegroundColor Red; exit 1 }

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Agenten-Vorlage v3.0 -- Deploy (Windows) " -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ── 1. Python prüfen ────────────────────────────────────────────────────────
Step "Python-Version prüfen"
$pyVersion = python --version 2>&1
if ($pyVersion -match "Python 3") {
    Ok $pyVersion
} else {
    Fail "Python 3 nicht gefunden. Installiere Python 3.9+."
}

# ── 2. Dependencies installieren ────────────────────────────────────────────
Step "Abhaengigkeiten installieren (requirements.txt)"
if ($DryRun) {
    Warn "Dry-Run: pip install uebersprungen"
} else {
    python -m pip install -r requirements.txt -q
    Ok "requirements.txt installiert"
}

# ── 3. Verzeichnisse anlegen ─────────────────────────────────────────────────
Step "Verzeichnisstruktur anlegen"
$dirs = @("logs", "state", "output", "output\reports", "output\data", "output\logs", "skills", "agents")
foreach ($dir in $dirs) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Ok "$dir\"
}

# ── 4. .env prüfen ──────────────────────────────────────────────────────────
Step ".env Credentials prüfen"
if (-not (Test-Path ".env")) {
    if (Test-Path ".env.example") {
        Copy-Item ".env.example" ".env"
        Warn ".env aus .env.example erstellt -- bitte API-Keys eintragen!"
    } else {
        Warn ".env fehlt und kein .env.example vorhanden"
    }
} else {
    Ok ".env vorhanden"
    $envContent = Get-Content ".env" -Raw -ErrorAction SilentlyContinue
    if ($envContent -match "DEIN_") {
        Warn ".env enthaelt noch Platzhalter -- API-Keys eintragen"
    }
}

# ── 5. Manifest validieren ───────────────────────────────────────────────────
Step "Manifest validieren (check.py)"
if ($SkipCheck) {
    Warn "check.py uebersprungen (-SkipCheck)"
} else {
    $checkResult = python check.py 2>&1
    Write-Host $checkResult
    if ($LASTEXITCODE -ne 0 -and -not $DryRun) {
        Fail "check.py: kritische Fehler -- deployment abgebrochen"
    }
    Ok "check.py ausgefuehrt"
}

# ── 6. Schnell-Test ──────────────────────────────────────────────────────────
Step "Agent-Status pruefen"
if ($DryRun) {
    Warn "Dry-Run: agent.py --status uebersprungen"
} else {
    python agent.py --status 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Ok "agent.py --status: ok"
    } else {
        Warn "agent.py --status schlug fehl (Credentials fehlen?)"
    }
}

# ── Fertig ────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "============================================" -ForegroundColor Green
Write-Host "  Deployment abgeschlossen                  " -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Green
Write-Host ""
Write-Host "  Starten:    python agent.py"
Write-Host "  Dauerlauf:  python agent.py --loop"
Write-Host "  Task:       python agent.py --task `"Meine Aufgabe`""
Write-Host "  Status:     python agent.py --status"
Write-Host ""
