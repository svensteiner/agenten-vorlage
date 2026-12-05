
# Gmail und Kalender über die offiziellen Google-MCP-Server

Lokaler, **lesender** Pilot: Gmail-Ausschnitte und Termine im Hauptkalender
anzeigen. Nur die beiden festen Leseoperationen search_threads und list_events;
kein direkter REST-Ersatz, keine modellgesteuerten Werkzeugaufrufe und kein Ausweichen
auf einen anderen Endpunkt, wenn Google die Anfrage ablehnt oder eine Freigabe verlangt.

## Verbinden

1. Googles [Einrichtung für persönliche Nutzung](https://developers.google.com/workspace/guides/configure-mcp-servers#quick-setup-for-personal-use)
   verwenden, dort **Desktop app** auswählen und die MCP-Dienste für Gmail und Kalender
   aktivieren; der OAuth-Client muss als **für einen KI-Agenten** markiert sein. Bei
   einem verwalteten Workspace-Konto gelten zusätzlich die Freigaben des Administrators.
   Das heruntergeladene Client-JSON außerhalb des Repositories und der Agenten-Workspaces ablegen.
2. Am eigenen PC aus dem Projektordner:

~~~powershell
python -m pip install -e ".[google]"
python -m agentkit google connect --client "$HOME\Downloads\google-desktop-client.json" --permission gmail --permission calendar
python -m agentkit google inbox --limit 5
python -m agentkit google calendar --days 7
~~~

3. Google-Freigabe im geöffneten Browser selbst prüfen und erteilen. Der lokale
   Schlüsselbund speichert nur die OAuth-Anmeldung, keine abgerufenen Nachrichten oder
   Termine. Für Mail allein oder Kalender allein genügt die jeweilige Lesefreigabe.
   Bei Zugriff verweigert: MCP-Aktivierung, Kennzeichnung des Desktop-Clients, Konto
   und gegebenenfalls Administratorfreigabe prüfen, keine zusätzliche breite Freigabe
   auf Verdacht erteilen.

Falls für die App statt Personal Mode **External / Testing** verwendet wird, läuft
bei diesen Berechtigungen das Google-Refresh-Token nach sieben Tagen ab; dann erneut
mit derselben Lesefreigabe verbinden. [Google: Ablauf von OAuth-Token](https://developers.google.com/identity/protocols/oauth2#expiration).

## Was angeboten wird und was offen bleibt

- Mail: begrenzte Posteingangsausschnitte ohne Anhänge oder vollständige Nachrichten.
  Optional nach Absender/Kriterien eingrenzen: google inbox --query "from:…".
  Unterdrückte Daten oder weitere Ergebnisse werden, soweit Google sie meldet, gekennzeichnet.
- Kalender: der Hauptkalender, standardmäßig die nächsten sieben Tage. Für andere
  Zeitfenster die Zeitzone nennen, z. B. google calendar --days 14 --timezone Europe/Vienna.
  Das ist eine Terminübersicht, keine verlässliche Freigabe eines freien Zeitfensters.
- Das Ergebnis geht nur an die lokale Konsole. Es wird nicht automatisch in AgentKit-Läufe,
  Modellkontext, Artefakte oder permanente Laufprotokolle übernommen. Etwaige
  Konsolenmitschnitte oder manuelle Weitergabe liegen außerhalb des Werkzeugs.
- Schreiben ist deaktiviert: keine Archivierung, Einladungen oder Kalenderblöcke.
  Insbesondere stellt die öffentliche MCP-Dokumentation keinen gleichwertigen garantierten
  Überlappungscheck oder eine vom Client festgelegte Event-ID für sichere Wiederholungen bereit.
- Tests prüfen das MCP-Protokoll, die erlaubten Operationen und den lokalen OAuth-Ablauf
  gegen Fixtures; das konkrete Konto wurde noch nicht freigegeben oder live getestet.

Zum Trennen: python -m agentkit google disconnect löscht die lokale Anmeldung.
Zugriff bei Bedarf zusätzlich unter [Google-Konto: Verbindungen](https://myaccount.google.com/connections)
widerrufen.

Referenzen: [Gmail-Suche](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/search_threads),
[Kalenderliste](https://developers.google.com/workspace/calendar/api/v3/reference/mcp/tools_list/list_events)
und [Workspace AI Tools Addendum](https://workspace.google.com/terms/ai-tools/).

