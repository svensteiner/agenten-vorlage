# BMD NTCS: beaufsichtigter Pilot ohne API

## Erster Pilot

1. Am Windows-PC selbst in BMD anmelden. Einen Testmandanten mit Testdaten und moeglichst ein Lesekonto nutzen. Bei Remote Desktop muss die benoetigte Ansicht im freigegebenen Fenster sichtbar sein.
2. Mandant, Modul und Periode oeffnen. Nur dieses Fenster an den freigegebenen Desktop-Host uebergeben.
3. Beispielauftrag: "Im bereits offenen Testmandanten die Buchungsliste fuer Oktober 2026 anzeigen und die sichtbare Anzahl melden. Nichts exportieren, speichern oder buchen." Abweichung oder fehlende Anzeige melden, nicht raten.
4. Die Pilotperson vergleicht Kontext und Rueckmeldung am Bildschirm. Ohne sichtbaren Nachweis oder bei einem Dialog stoppt der Pilot. Fuer den Test bewusst auch einmal den falschen Mandanten oeffnen: Der Agent muss ablehnen, nicht selbst wechseln.

BMD verwendet fuer die eigenen FIBU-Uebungen ebenfalls eine Testfirma
([BMD-FIBU-Schulung](https://www.bmd.com/at/akademie/akademieshop/seminar/d/webakademie-fibu-aufbau-11331/29)).
Fuer den Pilot genuegt eine vorhandene Testfirma. Waehle eine Periode mit bekannten
Testbuchungen und vergleiche neben der Anzahl zwei sichtbare Felder mit dem Journal.

Der Skill ist im mitgelieferten BMD-Agenten der Rolle `bmd-operator` zugeordnet.
Fuer andere BMD-Pakete:

```powershell
python -m agentkit add-skill --agent ".\pfad\zum\agenten" --skill bmd-desktop-handoff --role bmd-operator
```

Der native Auftragsprompt (`agentkit native-prompt`) kann an einen bereits autorisierten
Desktop-Host gegeben werden. Ein normaler AgentKit-CLI-Lauf oder das Stecken des Skills
stellt keine Bildschirmsteuerung bereit. Ein Host ohne geeignetes Werkzeug darf nur
einen Bedienplan liefern. Die schreibende BMD-Bedienung ist nicht Bestandteil des Piloten.

## Weitere Ausbaustufe

Einen Schreibadapter erst qualifizieren, wenn der konkrete Ablauf am Testmandanten
eindeutig und wiederholbar ist. Eine validierte CSV zuerst ausserhalb von BMD pruefen.
Nicht voraussetzen, dass ein als Import beschrifteter Dialog eine reine Vorschau bietet.
Vor produktiver Nutzung braucht es getrennte Bedienrechte, Vier-Augen-Freigabe
und einen verifizierbaren Vorher-/Nachher-Nachweis. Eine unklare Wirkung darf nie
automatisch wiederholt werden. Die bestehende Schnittstellenbeschreibung bleibt
[der Adaptervertrag](../agents/bmd-tax-advisor/references/bmd-adapter-contract.md).
