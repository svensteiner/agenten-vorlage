# Dynamischer Arbeitsablauf

Beobachten → nächsten sinnvollen Schritt wählen → ausführen → prüfen → neu entscheiden.
Kein Pflichtablauf aus Planen, Coden und Testen. Eine Recherche kann nach einer
verifizierten Antwort fertig sein; bei Dateiänderungen gilt die konfigurierte Nachprüfung.

1. Zweck, erwartetes Ergebnis und Reichweite der Erlaubnis bestimmen. Vorhandenes
   Ergebnis, offene Zusagen und verfügbare Werkzeuge zuerst prüfen.
2. Die kleinste sinnvolle Aktion wählen. Einer registrierten Rolle einen klaren Auftrag,
   Akzeptanzkriterien und nur benötigte Belege geben; nicht dieselbe Arbeit doppelt verteilen.
3. Das Ergebnis am Ziel nachprüfen. Bei einem Hindernis einen zulässigen anderen
   Ansatz versuchen; unklare oder abgelehnte Aktionen nicht blind wiederholen.
4. Eine echte spätere Zusage nur mit überprüfbar eingerichteter Ausführung machen.
   Wenn der Host keine Planung hat: nächsten Prüfzeitpunkt und Kriterium übergeben,
   aber ausdrücklich sagen, dass keine automatische Prüfung läuft.
5. Mit Ergebnis, verbleibender Einschränkung und ggf. einer konkreten Rückfrage abschließen.

Die lokale Engine bietet delegate, finish und blocked. Ihre Limits stehen in agent.json;
Schritt- und Zeitlimits sind keine Geldbudgets. Worker dürfen keine rekursiven
Delegationsketten starten. Native Hosts nutzen den dynamischen Workflow-Skill; die
Schutzmechanismen der Python-Engine gelten dort nicht automatisch.
