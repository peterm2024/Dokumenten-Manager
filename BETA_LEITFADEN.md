# Beta-Test: Leitfaden für Tester

Danke fürs Mitmachen. Diese Seite ist alles, was du zum Loslegen brauchst.

## 1. Was das Programm tut

Der Dokumenten-Manager verwaltet PDF-Dokumente (Rechnungen, Verträge, Bescheide, Scans) in einer normalen Ordnerstruktur auf deinem Rechner. Titel, Tags und Datum schreibt er **direkt in die PDF-Dateien** (in deren Metadaten - der Inhalt bleibt unverändert). Es gibt keine Datenbank, keinen Online-Dienst, keine Anmeldung: Deine Dokumente bleiben, wo sie sind, und alles läuft auf deinem PC. Optional hilft eine lokale KI beim Beschriften und Einsortieren.

## 2. Einrichtung (5 Minuten)

1. `DokumentenManager.exe` von der [Releases-Seite](https://github.com/peterm2024/Dokumenten-Manager/releases) herunterladen und in einen **eigenen Ordner** legen (z.B. `C:\Programme-Portabel\DokumentenManager\`). Das Programm legt seine Einstellungen daneben ab; es braucht keine Installation.
2. Beim ersten Start fragt Windows SmartScreen nach („Weitere Informationen" → „Trotzdem ausführen"). Die Datei ist nicht signiert, das ist bei einem Einzelentwickler-Programm normal.
3. Das Programm bietet an, einen Dokumentenordner unter `Dokumente\KID` anzulegen. „Ja" ist für den Test der einfachste Weg.
4. **Wichtig:** Zum Kennenlernen bitte mit **Kopien** deiner Dokumente arbeiten - das Programm schreibt in die Dateien. Gelöschte Dateien landen im Papierkorb der Sammlung, nicht im Nichts.
5. Hilfe → Schnellstart lesen (2 Minuten), dann ein paar PDFs in den Ordner `0_Posteingang` legen.

## 3. KI - mit oder ohne

Alles außer den KI-Funktionen läuft ohne weitere Software. Für Titelvorschlag, Ablage-Vorschau, Vollautomatik, Begleitet erfassen und das Vorlesen fürs Wiki braucht es ein [Ollama](https://ollama.com) auf diesem PC oder einem Rechner im Heimnetz. Steht der Server woanders, etwa bei Angehörigen, verbindet [Tailscale](https://tailscale.com) beide Rechner privat und verschlüsselt, ohne Portfreigabe am Router - im Programm erklärt unter Hilfe → „KI-Server aus der Ferne (Tailscale)".

Einrichtung auf dem eigenen PC:

1. Ollama für Windows installieren (läuft als Hintergrunddienst, hört nur auf diesem PC).
2. In der Eingabeaufforderung das Modell laden (einmalig, rund 7 GB): `ollama pull qwen3.5:9b`, empfohlen dazu das Entscheidungsmodell für die Zweitmeinung zur Ordnerwahl (rund 10 GB): `ollama pull clef-flash:9b`. Wer schon `qwen2.5vl:7b` geladen hat: es läuft weiter; zum Umstieg `qwen3.5:9b` laden und unter Datei → Einstellungen → KI-Server als Modell wählen (legt deutlich seltener falsch ab).
3. Im Programm unter Datei → Einstellungen → KI-Server „Verbindung testen" klicken. Der Punkt rechts in der Suchleiste wird grün.

Wie schnell die KI antwortet, hängt fast nur von der Grafikkarte ab. Richtwerte je Dokument:

| Rechner | Dauer je Dokument | Bemerkung |
|---|---|---|
| nur Prozessor (ohne Grafikkarte) | 2 bis 10 Minuten | mind. 16 GB Arbeitsspeicher; in den Einstellungen „KI ohne Grafikkarte zulassen" ankreuzen |
| Grafik im Prozessor (integriert) | wie nur Prozessor | Ollama nutzt integrierte Grafik unter Windows in der Regel nicht |
| eigene Grafikkarte mit 8 GB | 10 bis 20 Sekunden | beide Modelle teils im Arbeitsspeicher, geht trotzdem gut |
| eigene Grafikkarte mit 16 GB | 8 bis 15 Sekunden | alles im Grafikspeicher - der gedachte Normalfall |

Ohne Grafikkarte ist die KI nichts zum Zuschauen, aber die Vollautomatik läuft unbeaufsichtigt - ein Stapel Scans ist dann über Nacht abgelegt. Wie schnell der eigene Rechner ist, misst Tools → KI-Helfer → Benchmark; das kopierte Ergebnis ist eine willkommene Rückmeldung. Ohne KI ist das Programm trotzdem vollständig nutzbar; die KI-Einträge im Menü sind dann ausgegraut.

## 3a. Rechner ohne Aufsicht: Dienstmodus

Für einen Rechner, an dem niemand sitzt, etwa einen Scan-Platz im Büro: `DokumentenManager.exe --dienst` startet ohne Hauptfenster direkt in die Hintergrund-Automatik. Auf dem Bildschirm steht nur ihr Statusfenster mit Zustand und Tageszähler („Heute: 12 abgelegt, 2 unsicher“). Ein Dokument ist dort nur 30 Sekunden zu sehen, danach steht an seiner Stelle nur noch „abgelegt“ oder „unsicher“ (einstellbar unter Datei → Einstellungen → Vollautomatik).

1. Das Programm einmal normal starten: Sammlung wählen, KI-Server eintragen, „Verbindung testen“. Liegt die Sammlung auf einem Netzlaufwerk, den Ordner als `\\server\freigabe\…` wählen, nicht über einen Laufwerksbuchstaben - der ist beim automatischen Start oft noch nicht verbunden. Ist die Sammlung beim Start noch nicht erreichbar, wartet der Dienst bis zu 10 Minuten darauf und zeigt das an; erst danach meldet er einen Fehler.
2. Datei → Einstellungen → Vollautomatik: „Nach der Windows-Anmeldung im Dienstmodus starten“ anhaken. Das gilt für das angemeldete Windows-Konto und die EXE an ihrem jetzigen Platz; nach einem Umzug der EXE das Häkchen neu setzen. Eine früher von Hand angelegte Verknüpfung mit `--dienst` im Autostart-Ordner vorher löschen, sonst startet der Dienst zweimal und meldet das. Zum Ausprobieren gibt es dort „Jetzt im Dienstmodus starten…“.
3. In den Energieoptionen Bildschirm-Aus ist erlaubt, aber Energiesparen und Ruhezustand auf „Nie“ stellen. Damit der Dienst nach einem Windows-Update von selbst wiederkommt, meldet sich das Konto am besten automatisch an.
4. Beenden über „Dienst beenden“ im Statusfenster (mit Rückfrage). Danach öffnet ein normaler Start wieder die Oberfläche; solange der Dienst läuft, sagt ein Doppelklick auf das Programm das.

Liegt die Sammlung auf einem Netzlaufwerk, legt der Dienst die Datei „KID überwacht diesen Posteingang.txt“ in den Posteingang. Ein Dokumenten-Manager auf einem anderen Rechner lässt seine Hintergrund-Automatik dann aus und sagt das im Statusfenster. Seinen Suchindex hält jeder Rechner in diesem Fall auf der eigenen Platte. Der KI-Server hat keine Anmeldung: Seinen Port (11434) im Netz nur für die Rechner freigeben, die ihn nutzen.

## 3b. Welche Verbindungen das Programm aufbaut

Das Programm sendet nichts an Cloud-Dienste und hat keine Telemetrie. Es gibt genau drei Verbindungen:

- **KI-Server** (Adresse unter Datei → Einstellungen → KI-Server, Standard `http://localhost:11434`): Für jedes Dokument, das die KI lesen soll, geht ein Bild der ersten Seite dorthin. Liegt der Server auf einem anderen Rechner, läuft dieses Bild über `http://` unverschlüsselt durchs Netz - dann den Port nur für die nutzenden Rechner freigeben oder einen Proxy mit `https://` davorsetzen (die Adresse darf mit `https://` beginnen). Ohne KI-Server bleibt alles lokal, die KI-Einträge sind ausgegraut.
- **Versionsprüfung** beim Start: fragt die Releases-Seite auf github.com ab, sendet dabei keine Daten über die Sammlung. Ohne Internet schweigt sie. Abschalten unter Datei → Einstellungen → Allgemein → „Beim Programmstart auf eine neue Version prüfen“. Im Dienstmodus läuft sie nie.
- **Wecken per Netzwerk** (nur wenn unter KI-Server eine MAC-Adresse eingetragen ist): ein Weck-Paket an den KI-Server im eigenen Netz.

Links in der Hilfe öffnen den Browser nur auf Klick. Das Vollautomatik-Protokoll mit Dateinamen und Titeln liegt im Daten-Ordner neben der Sammlung, mit denselben Zugriffsrechten wie die Dokumente.

Die SHA-256-Prüfsumme der EXE steht in jedem Release (Datei `DokumentenManager.exe.sha256` und in den Notizen); prüfen mit `Get-FileHash DokumentenManager.exe` in PowerShell. Wer der fertigen EXE nicht vertrauen will, baut sie aus dem Quellcode selbst (`python build_exe.py`, siehe ENTWICKLER.md).

## 4. Was wir gerne getestet hätten

- **Ersteinrichtung und erster Eindruck:** Kommst du ohne Erklärung zurecht? Wo hast du gestutzt?
- **Beschriften:** Titel, Tags, Datum vergeben; Tags aus dem Katalog links unten zuweisen; Auto-Save.
- **Suchen:** Text, Tags (im Suchfeld werden bekannte Tags blau), Datum („2021" oder „07.2021" reicht), Inhalt (OCR). Ein Wort in Anführungszeichen findet nur genau dieses Wort.
- **Ordnen:** Dateien per Maus verschieben, umbenennen, löschen (Papierkorb), Standard-Ordnerstruktur.
- **Werkzeuge:** Dubletten finden, Dateinamen aufräumen, PDF-Inspektor.
- **Mit KI:** Titel vorschlagen (Tags nur aus deinem Katalog, per Klick), Ablage-Vorschau (zeigt nur an, ändert nichts), dann die Vollautomatik mit dem Posteingang.
- **Begleitet erfassen** (Tools → Vollautomatik): den Posteingang Dokument für Dokument durchgehen, KID schlägt vor, du bestätigst oder korrigierst. Gedacht für eine neue oder große Sammlung.
- **Mails importieren** (Tools → Vollautomatik → „Mails importieren…“): KID sucht beim Öffnen des Fensters Thunderbird und klassisches Outlook und arbeitet nur auf einer Kopie der Mail-Dateien. Alternativ lässt sich eine .pst, .ost, mbox- oder .eml-Datei von Hand wählen, auch ein ganzer Ordner davon. Nach dem Einlesen sucht man wie im Hauptfenster, etwa „Stadtwerke 2024“, und hakt die gewünschten Mails an. Sie kommen als PDF mit der Original-Mail darin in den Posteingang oder direkt in einen gewählten Ordner. Zum Kennenlernen reicht eine Suche nach einem Absender. Stimmt danach etwas in deinem Mail-Programm nicht, bitte sofort melden.
- **Wiki** (Tools → KI-Helfer → „Wiki…“ oder Rechtsklick auf ein Dokument → „Wiki“): ein Nachschlagewerk zu Personen, Firmen, Immobilien, Verträgen und mehr. Die KI listet auf, wer und was in einem Dokument vorkommt, du hakst an, was ins Wiki soll. Jede Angabe nennt ihr Dokument und das Zitat.
- **Auf deinem Bildschirm:** Skalierung 125 % oder größere Windows-Textgröße - ist alles lesbar, wird etwas abgeschnitten?

## 5. Bekannte Grenzen

- Nur PDF-Dateien. Andere Dateitypen werden nicht angezeigt, Mails werden beim Import zu PDFs.
- Die Suche nach Thunderbird und Outlook ist neu und bisher nur an nachgebauten Testdaten erprobt. KID liest dort nur und arbeitet auf einer Kopie. Das neue Outlook und Windows Mail halten ihre Mails online oder in eigener Form, KID kann sie nicht übernehmen und sagt das im Fenster.
- Die KI kann beim Vorlesen fürs Wiki Werte falsch lesen oder falsch zuordnen. Vor dem Anhaken bitte das Zitat ansehen, wichtige Zahlen im Dokument nachsehen.
- Windows. Andere Systeme sind nicht getestet.
- Die KI liest manche Scans falsch (Ziffern, kleine Schrift); neue Tags, die du einträgst, landen im Katalog unter „Neu" und wollen gelegentlich aufgeräumt werden.
- Die Hilfetexte sind noch nicht in der Endfassung.
- Es gibt keine automatische Aktualisierung. Das Programm sagt aber beim Start Bescheid, wenn auf der Releases-Seite eine neuere Version liegt (auch von Hand: Hilfe → „Auf neue Version prüfen…"); die neue EXE einfach über die alte kopieren, die Einstellungen bleiben erhalten.

## 6. Rückmeldung

Am hilfreichsten ist eine Rückmeldung mit diesen drei Dingen:

1. **Versionsnummer** aus der Titelleiste (z.B. „v0.9.17").
2. **Was du getan hast und was stattdessen passiert ist** - gerne mit Bildschirmfoto.
3. Die **Protokolldatei**: Datei → „Protokoll-Datei (Log) öffnen", Inhalt kopieren oder Datei anhängen. Erscheint ein Fenster „Interner Fehler", bitte dort „Ja" wählen, dann ist das Protokoll schon offen. Startet das Programm gar nicht erst, liegt neben der EXE eine Datei `startfehler.txt`.

Rückmeldungen als [GitHub-Issue](https://github.com/peterm2024/Dokumenten-Manager/issues) oder direkt an den Entwickler. Auch „hat alles funktioniert" ist eine wertvolle Rückmeldung.

## 7. Lizenz und Quellcode

Der Dokumenten-Manager ist freie Software unter der GNU Affero General Public License v3.0 (AGPL-3.0, Lizenztext: [LICENSE](https://github.com/peterm2024/Dokumenten-Manager/blob/main/LICENSE)). Der Quellcode wird in einem eigenen Schritt veröffentlicht; bis dahin gibt es ihn auf Anfrage - per [GitHub-Issue](https://github.com/peterm2024/Dokumenten-Manager/issues) oder direkt beim Entwickler.
