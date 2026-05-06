#!/usr/bin/env bash
# deploy.sh — Agent-Vorlage Installation & Validierung
#
# Verwendung:
#   bash deploy.sh           # Standard-Deployment
#   bash deploy.sh --dry-run # Nur Validierung, kein Start
#   bash deploy.sh --skip-check  # Ohne check.py (nicht empfohlen)
#
# Was dieses Script tut:
#   1. Python-Abhängigkeiten installieren
#   2. Verzeichnisstruktur anlegen
#   3. Manifest validieren (check.py)
#   4. .env prüfen
#   5. Schnell-Test (agent.py --status)

set -euo pipefail

DRY_RUN=false
SKIP_CHECK=false

for arg in "$@"; do
    case $arg in
        --dry-run)    DRY_RUN=true ;;
        --skip-check) SKIP_CHECK=true ;;
    esac
done

BLUE="\033[1;34m"
GREEN="\033[1;32m"
YELLOW="\033[1;33m"
RED="\033[1;31m"
RESET="\033[0m"

step()  { echo -e "${BLUE}==>${RESET} $*"; }
ok()    { echo -e "  ${GREEN}✓${RESET} $*"; }
warn()  { echo -e "  ${YELLOW}⚠${RESET}  $*"; }
fail()  { echo -e "  ${RED}✗${RESET}  $*"; exit 1; }

echo ""
echo -e "${BLUE}╔══════════════════════════════════════╗${RESET}"
echo -e "${BLUE}║  Agenten-Vorlage v3.0 — Deploy       ║${RESET}"
echo -e "${BLUE}╚══════════════════════════════════════╝${RESET}"
echo ""

# ── 1. Python prüfen ────────────────────────────────────────────────────────
step "Python-Version prüfen"
python_version=$(python --version 2>&1 || python3 --version 2>&1 || echo "not found")
if echo "$python_version" | grep -q "Python 3"; then
    ok "$python_version"
    PYTHON=python
else
    fail "Python 3 nicht gefunden. Installiere Python 3.9+."
fi

# ── 2. Dependencies installieren ────────────────────────────────────────────
step "Abhängigkeiten installieren (requirements.txt)"
if $DRY_RUN; then
    warn "Dry-Run: pip install übersprungen"
else
    $PYTHON -m pip install -r requirements.txt -q && ok "requirements.txt installiert"
fi

# ── 3. Verzeichnisse anlegen ─────────────────────────────────────────────────
step "Verzeichnisstruktur anlegen"
for dir in logs state output output/reports output/data output/logs skills agents; do
    mkdir -p "$dir"
    ok "$dir/"
done

# ── 4. .env prüfen ──────────────────────────────────────────────────────────
step ".env Credentials prüfen"
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        cp ".env.example" ".env"
        warn ".env aus .env.example erstellt — bitte API-Keys eintragen!"
    else
        warn ".env fehlt und kein .env.example vorhanden"
    fi
else
    ok ".env vorhanden"
    # Prüfen ob Platzhalter noch drin sind
    if grep -q "DEIN_" ".env" 2>/dev/null; then
        warn ".env enthält noch Platzhalter — API-Keys eintragen"
    fi
fi

# ── 5. Manifest validieren ───────────────────────────────────────────────────
step "Manifest validieren (check.py)"
if $SKIP_CHECK; then
    warn "check.py übersprungen (--skip-check)"
elif $DRY_RUN; then
    $PYTHON check.py && ok "check.py: alle Checks bestanden" || warn "check.py: Warnungen gefunden"
else
    if ! $PYTHON check.py; then
        fail "check.py: kritische Fehler — deployment abgebrochen"
    fi
    ok "check.py: alle Checks bestanden"
fi

# ── 6. Schnell-Test ──────────────────────────────────────────────────────────
step "Agent-Status prüfen"
if $DRY_RUN; then
    warn "Dry-Run: agent.py --status übersprungen"
else
    $PYTHON agent.py --status 2>/dev/null && ok "agent.py --status: ok" || warn "agent.py --status schlug fehl (Credentials fehlen?)"
fi

# ── Fertig ────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}╔══════════════════════════════════════╗${RESET}"
echo -e "${GREEN}║  Deployment abgeschlossen ✓           ║${RESET}"
echo -e "${GREEN}╚══════════════════════════════════════╝${RESET}"
echo ""
echo "  Starten:    python agent.py"
echo "  Dauerlauf:  python agent.py --loop"
echo "  Task:       python agent.py --task \"Meine Aufgabe\""
echo "  Status:     python agent.py --status"
echo ""
