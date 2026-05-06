"""setup_wizard.py — Einrichtungs-Assistent für die Agenten-Vorlage.

Führt den Benutzer in einfachem Deutsch durch die Einrichtung.
Keine IT-Kenntnisse erforderlich.

Fragt:
  1. Agent-Name
  2. Unternehmen / Kontext
  3. Hauptaufgaben (3 Stück)
  4. Was der Agent NICHT tun soll
  5. Sprache des Agenten
  6. Anthropic API-Key
  7. Benachrichtigungen (Telegram / Slack / keine)
  8. Wie oft soll der Agent laufen

Schreibt automatisch:
  - .env
  - SOUL.md (ausgefüllt)
  - manifest.yaml (Name + Beschreibung)
  - config.json

Testet am Ende ob alles funktioniert.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent

# ── Farben (nur wenn Terminal das unterstützt) ────────────────────────────

def _supports_color() -> bool:
    return sys.stdout.isatty() and os.name == "nt" or os.getenv("TERM") is not None


def _c(text: str, code: str) -> str:
    if not _supports_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def gruen(t: str) -> str: return _c(t, "92")
def gelb(t: str) -> str:  return _c(t, "93")
def blau(t: str) -> str:  return _c(t, "94")
def rot(t: str) -> str:   return _c(t, "91")
def fett(t: str) -> str:  return _c(t, "1")


# ── Ein/Ausgabe-Helfer ────────────────────────────────────────────────────

def zeige_header() -> None:
    print()
    print(fett("  ══════════════════════════════════════════════"))
    print(fett("    Agenten-Einrichtungs-Assistent"))
    print(fett("    Beantworte die Fragen — der Rest geht automatisch."))
    print(fett("  ══════════════════════════════════════════════"))
    print()


def frage(text: str, standard: str = "", geheim: bool = False) -> str:
    """Stellt eine Frage und gibt die Antwort zurück."""
    hinweis = f" [{standard}]" if standard else ""
    prompt = f"  {blau('?')} {text}{hinweis}: "
    while True:
        if geheim:
            import getpass
            antwort = getpass.getpass(prompt)
        else:
            antwort = input(prompt).strip()
        if antwort:
            return antwort
        if standard:
            return standard
        print(f"  {gelb('Bitte eine Antwort eingeben.')}")


def frage_ja_nein(text: str, standard: bool = True) -> bool:
    hinweis = "[J/n]" if standard else "[j/N]"
    antwort = input(f"  {blau('?')} {text} {hinweis}: ").strip().lower()
    if not antwort:
        return standard
    return antwort in ("j", "ja", "y", "yes")


def schritt(nr: int, gesamt: int, titel: str) -> None:
    print(f"\n  {gruen(f'[{nr}/{gesamt}]')} {fett(titel)}")
    print(f"  {'─' * 50}")


def ok(msg: str) -> None:
    print(f"  {gruen('✓')} {msg}")


def fehler(msg: str) -> None:
    print(f"  {rot('✗')} {msg}")


def info(msg: str) -> None:
    print(f"  {gelb('→')} {msg}")


# ── Daten sammeln ─────────────────────────────────────────────────────────

def sammle_daten() -> dict:
    daten: dict = {}
    gesamt = 7

    # 1. Agent-Name
    schritt(1, gesamt, "Wie heißt dein Agent?")
    info("Beispiele: Marketing-Assistent, Verkaufs-Agent, Research-Agent")
    daten["name"] = frage("Agent-Name", "Mein-Agent")

    # 2. Kontext
    schritt(2, gesamt, "Für wen / wofür arbeitet der Agent?")
    info("Beispiel: Für Müller GmbH — hilft dem Vertriebsteam")
    daten["unternehmen"] = frage("Unternehmen oder Kontext", "Mein Unternehmen")

    # 3. Hauptaufgaben
    schritt(3, gesamt, "Was sind die 3 Hauptaufgaben des Agenten?")
    info("Sei konkret — je genauer, desto besser die Ergebnisse.")
    aufgaben = []
    for i in range(1, 4):
        beispiele = {
            1: "z.B. LinkedIn-Posts erstellen und veröffentlichen",
            2: "z.B. Wöchentlichen Report über Verkaufszahlen erstellen",
            3: "z.B. Eingehende E-Mails kategorisieren und beantworten",
        }
        a = frage(f"Aufgabe {i}", beispiele.get(i, ""))
        aufgaben.append(a)
    daten["aufgaben"] = aufgaben

    # 4. Verbote
    schritt(4, gesamt, "Was soll der Agent NICHT tun?")
    info("Beispiel: Keine Zahlungen auslösen, keine Verträge unterschreiben")
    verbote_str = frage("Verbotene Aktionen", "Keine Zahlungen, keine externen Verträge")
    daten["verbote"] = [v.strip() for v in verbote_str.split(",")]

    # 5. API-Key
    schritt(5, gesamt, "Anthropic API-Key eingeben")
    info("Hol dir einen Key auf: console.anthropic.com → API Keys")
    info("Der Key beginnt mit 'sk-ant-'")
    while True:
        key = frage("API-Key", geheim=True)
        if key.startswith("sk-ant-") or key.startswith("sk-"):
            daten["api_key"] = key
            ok("API-Key format sieht gut aus")
            break
        if frage_ja_nein(f"Der Key sieht ungewöhnlich aus ('{key[:10]}...'). Trotzdem verwenden?", standard=False):
            daten["api_key"] = key
            break
        info("Bitte nochmal eingeben.")

    # 6. Benachrichtigungen
    schritt(6, gesamt, "Soll der Agent Benachrichtigungen senden?")
    info("Der Agent kann dich per Telegram oder Slack informieren wenn etwas passiert.")
    will_notify = frage_ja_nein("Benachrichtigungen einrichten?", standard=False)
    daten["notify_kanal"] = None
    daten["notify_token"] = None
    daten["notify_chat_id"] = None
    daten["notify_webhook"] = None

    if will_notify:
        print()
        print("  Welcher Kanal?")
        print("    1) Telegram")
        print("    2) Slack")
        wahl = frage("Auswahl (1 oder 2)", "1")
        if wahl == "1":
            daten["notify_kanal"] = "telegram"
            info("Telegram Bot-Token: BotFather → /newbot → Token kopieren")
            daten["notify_token"] = frage("Telegram Bot-Token")
            info("Chat-ID: schreib deinem Bot eine Nachricht, dann https://api.telegram.org/bot<TOKEN>/getUpdates")
            daten["notify_chat_id"] = frage("Telegram Chat-ID")
        else:
            daten["notify_kanal"] = "slack"
            info("Slack Webhook: api.slack.com → Apps → Incoming Webhooks")
            daten["notify_webhook"] = frage("Slack Webhook-URL")

    # 7. Loop-Intervall
    schritt(7, gesamt, "Wie oft soll der Agent automatisch prüfen?")
    info("Beispiel: 60 = jede Stunde, 1440 = einmal täglich")
    while True:
        intervall_str = frage("Minuten zwischen Prüfungen", "60")
        try:
            intervall = int(intervall_str)
            if 1 <= intervall <= 10080:
                daten["loop_intervall"] = intervall
                break
            info("Bitte eine Zahl zwischen 1 und 10080 eingeben.")
        except ValueError:
            info("Bitte eine Zahl eingeben.")

    return daten


# ── Konfiguration schreiben ───────────────────────────────────────────────

def schreibe_env(daten: dict) -> None:
    lines = [
        "# API-Keys — nicht weitergeben!",
        f"ANTHROPIC_API_KEY={daten['api_key']}",
        "",
    ]
    if daten.get("notify_kanal") == "telegram":
        lines += [
            f"TELEGRAM_BOT_TOKEN={daten['notify_token']}",
            f"TELEGRAM_CHAT_ID={daten['notify_chat_id']}",
        ]
    elif daten.get("notify_kanal") == "slack":
        lines += [f"SLACK_WEBHOOK_URL={daten['notify_webhook']}"]

    (ROOT / ".env").write_text("\n".join(lines), encoding="utf-8")
    ok(".env geschrieben")


def schreibe_config(daten: dict) -> None:
    agent_slug = re.sub(r"[^a-z0-9_-]", "-", daten["name"].lower()).strip("-")
    cfg = {
        "agent_name": agent_slug,
        "loop_interval_minutes": daten["loop_intervall"],
        "max_retries": 2,
        "quality_threshold": 7,
        "proactive": True,
        "challenge_enabled": False,
        "model_anthropic_fast": "claude-haiku-4-5-20251001",
        "model_anthropic_smart": "claude-sonnet-4-6",
    }
    (ROOT / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ok("config.json geschrieben")


def schreibe_soul(daten: dict) -> None:
    aufgaben_str = "\n".join(f"{i+1}. {a}" for i, a in enumerate(daten["aufgaben"]))
    verbote_str = "\n".join(f"- [ ] {v}" for v in daten["verbote"])

    soul = f"""# {daten['name']} — SOUL

## Identität

**Name:** {daten['name']}
**Unternehmen:** {daten['unternehmen']}
**Erstellt am:** {datetime.now().strftime('%Y-%m-%d')}

Du bist kein Script — du bist ein autonomer Spezialist.
Du entscheidest selbstständig WIE du deine Aufgaben erreichst.

## Hauptaufgaben

{aufgaben_str}

## Verbotene Aktionen

{verbote_str}

## Qualitätsstandard

- Mindest-Score: 7/10 bevor eine Aktion ausgeführt wird
- Max. Versuche: 2 bei LLM-Calls, 3 bei API-Calls
- Immer prüfen: Wurde das heute schon gemacht?

## Lernziele

- Nach jeder Aktion: Was hat funktioniert, was nicht?
- Erkenntnisse in zukünftigen Entscheidungen berücksichtigen
"""
    (ROOT / "SOUL.md").write_text(soul, encoding="utf-8")
    ok("SOUL.md geschrieben")


def schreibe_manifest(daten: dict) -> None:
    pfad = ROOT / "manifest.yaml"
    if not pfad.exists():
        return

    try:
        import yaml
        with pfad.open(encoding="utf-8") as f:
            manifest = yaml.safe_load(f) or {}

        manifest["name"] = daten["name"]
        manifest["description"] = (
            f"Agent für {daten['unternehmen']}: "
            + ", ".join(daten["aufgaben"][:2])
        )

        with pfad.open("w", encoding="utf-8") as f:
            yaml.dump(manifest, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        ok("manifest.yaml aktualisiert")
    except Exception as exc:
        info(f"manifest.yaml konnte nicht aktualisiert werden: {exc}")


def schreibe_starten_bat(daten: dict) -> None:
    agent_slug = re.sub(r"[^a-z0-9_-]", "-", daten["name"].lower()).strip("-")
    bat = f"""@echo off
chcp 65001 >nul 2>&1
title {daten['name']}

echo.
echo  Starte {daten['name']}...
echo  (Fenster offen lassen — Strg+C zum Stoppen)
echo.

python agent.py --loop --interval {daten['loop_intervall']}

echo.
echo  Agent gestoppt.
pause
"""
    (ROOT / "STARTEN.bat").write_text(bat, encoding="utf-8")
    ok("STARTEN.bat aktualisiert")


# ── Selbsttest ────────────────────────────────────────────────────────────

def teste_setup() -> bool:
    print()
    info("Teste Einrichtung...")

    # 1. check.py
    result = subprocess.run(
        [sys.executable, "check.py"],
        capture_output=True, text=True, cwd=ROOT
    )
    if result.returncode != 0:
        fehler("check.py meldet Fehler:")
        print(result.stdout)
        return False
    ok("Manifest-Validierung bestanden")

    # 2. API-Verbindung testen
    try:
        import anthropic
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        client = anthropic.Anthropic()
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=10,
            messages=[{"role": "user", "content": "Antworte mit 'OK'"}],
        )
        ok(f"API-Verbindung funktioniert ({resp.usage.input_tokens} Tokens)")
    except Exception as exc:
        fehler(f"API-Verbindung fehlgeschlagen: {exc}")
        info("Bitte API-Key prüfen: console.anthropic.com")
        return False

    return True


# ── Haupt-Routine ─────────────────────────────────────────────────────────

def main() -> int:
    zeige_header()

    print(f"  {gelb('Was passiert jetzt:')}")
    print("  1. Du beantwortest 7 kurze Fragen")
    print("  2. Alle Dateien werden automatisch ausgefüllt")
    print("  3. Wir testen ob alles funktioniert")
    print("  4. Danach: STARTEN.bat doppelklicken")
    print()
    if not frage_ja_nein("Bereit? Los geht's", standard=True):
        print("  Einrichtung abgebrochen.")
        return 1

    # Daten sammeln
    daten = sammle_daten()

    # Konfiguration schreiben
    print(f"\n  {gruen('Schreibe Konfiguration...')}")
    schreibe_env(daten)
    schreibe_config(daten)
    schreibe_soul(daten)
    schreibe_manifest(daten)
    schreibe_starten_bat(daten)

    # Testen
    print()
    if not teste_setup():
        print()
        fehler("Einrichtung unvollständig — bitte Fehler oben beheben.")
        print()
        info("Häufige Probleme:")
        info("  API-Key falsch → console.anthropic.com → API Keys")
        info("  Kein Guthaben → console.anthropic.com → Billing")
        return 1

    # Erfolgsmeldung
    print()
    print(fett(f"  {'═' * 50}"))
    print(gruen(fett(f"  ✓ {daten['name']} ist eingerichtet!")))
    print(fett(f"  {'═' * 50}"))
    print()
    print(f"  {gelb('Nächste Schritte:')}")
    print(f"  → {fett('STARTEN.bat')} doppelklicken um den Agenten zu starten")
    print(f"  → Laufende Aufgaben in {fett('tasks.json')} eintragen")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
