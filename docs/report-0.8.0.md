# Stash HA 0.8.0 – technischer Abschlussbericht

[Auftrag #39](https://github.com/levtos/stash-ha/issues/39) · [PR #40](https://github.com/levtos/stash-ha/pull/40) · [bestätigter Entwurf](playback-0.8.0.md) · Basis v0.7.1 d8d1031

## 1. Ergebnis

Die Integration trennt die aktuelle Beobachtung von der wiederherstellbaren Historie. Neue Installationen starten mit zwölf Kernentitäten. Beim Upgrade bleiben die bisherigen 43 Entitäten grundsätzlich erhalten. Authentifizierte Hinweise können gezielte Beobachtungen auslösen. Keine zusätzliche Laufzeitkomponente auf Stash. Das Ersatzreview erfolgte durch ChatGPT und Benni. Das Go zur Implementierung gilt unabhängig von Merge, Veröffentlichung und Installation.

## 2. Ausgangsprobleme

Bei fehlender GraphQL-Struktur konnte die Liste aktiver Szenen leer erscheinen. Zwei misslungene Filmzählungen lieferten 0. Schreibvorgänge erreichten mehrere Server, einige ignorierten Fehler. Der Identify-Aufruf enthielt ein festes externes Ziel. Die beim Setup angelegte Webhook-View blieb über den Entry hinaus bestehen. Fehler bei der Bildbearbeitung konnten die Originaldaten freigeben. Direkte Bild-URLs umgingen den Schutz. Polling übertrug im Leerlauf immer wieder vollständige Metadaten.

## 3. Architektur und Entscheidungen

| Problem | Entscheidung und verworfene Alternative | Konsequenz |
|---|---|---|
| Gemeinsame globale Runtime | Typisierte ConfigEntry.runtime_data, zwei Koordinatoren mit always_update=False, eigene Transport-, Engine-, History-, Bild- und Projektionsmodule | Keine globale Clientliste. Statistik kann entfallen. Sichtbare Positionsänderungen erzeugen weiterhin Updates. |
| Große Entitätsmenge | Stabile Suffixe und konfigurierbare Projektion statt Löschen von Registry-Einträgen | Deaktivierte oder nicht präsentierte Entitäten können Registry-Zeilen behalten. |
| Erkennung ohne Sessionfeed | GraphQL plus optionale authentifizierte Hinweise. Kein Abgriff von Logs oder Pflichtplugin | Szene statt Session. Kurze nicht gespeicherte Wiedergaben bleiben unsichtbar. |
| Gruppierung über Neustart | Versionierter privater HA Store pro Entry mit einer abgeschlossenen Gruppe und einem offenen Checkpoint statt Verlaufstabelle | Lokale sensible Metadaten und begrenztes Verlustfenster bei Absturz. |
| Unzuverlässige Metadaten | Sammelabfrage auf aktive und letzte IDs, Eintrag nach 300 s verwerfen, negative Antworten mit begrenzten Wiederholungen | Titel können bis zum nächsten erfolgreichen Abruf fehlen. Fehlende Details verändern keine Dauerzähler. |

## 4. GraphQL-Vertrag

Die zwölf vom Prüftool erfassten Dokumente sind gegen das [öffentliche v0.32.0-Schema](https://github.com/stashapp/stash/tree/v0.32.0/graphql/schema) validiert. Eine Validierung gegen die private Installation bleibt offen. Der alte findMovies-Pfad wird mit einem Fixture geprüft.

* version.version dient der Verbindungsprüfung. Ein gemeinsames Statistikdokument liest version und counts aus findScenes, findGroups, findPerformers, findStudios, findTags, findImages, findGalleries und findSceneMarkers. Nur der konkrete Schemafehler zu findGroups aktiviert findMovies. Die Auswahl gilt für die Lebensdauer des Clients bzw. bis zum Versionswechsel. Fehler eines Felds machen den Statistikzyklus ungültig. Playback bleibt unabhängig.
* Activity liest die zehn zuletzt gezählten Szenen sowie bei Bedarf bereits beobachtete IDs über einen Alias. Pro Szene id, play_duration, last_played_at, resume_time und play_count. Details liest title, rating100, paths.screenshot, performers.name, tags.name, studio.name und files mit duration, width und height. IDs werden validiert und zusammengeführt. Keine Vollbibliotheksabfrage für Wiedergabe.
* configuration.general.stashBoxes fragt nur name und endpoint ab. metadataIdentify verwendet IdentifyMetadataInput mit genau einem genehmigten stash_box_endpoint. metadataScan, metadataClean, metadataGenerate und metadataAutoTag erhalten typisierte Eingaben. Cleanup behält den bisherigen serverweiten Umfang mit dryRun=false und einem leeren Pfadelement. Es wurde kein echter Cleanup ausgeführt. sceneGenerateScreenshot verlangt eine Job-ID. sceneSaveActivity muss true zurückgeben. Alle variablen Werte werden getrennt vom GraphQL-Text übergeben.

## 5. Erkennung und Grenzen

Der [Stash-Webplayer](https://github.com/stashapp/stash/blob/v0.32.0/ui/v2.5/src/components/ScenePlayer/track-activity.ts) meldet bei aktivem Tracking üblicherweise alle zehn gezählten Sekunden und bei Unterbrechungen. [SaveActivity](https://github.com/stashapp/stash/blob/v0.32.0/pkg/sqlite/scene.go) addiert die Spielzeit. Das letzte Zähldatum beweist keine laufende Sitzung. Der Resolver liefert keinen dedizierten Playback-Hook. Ein Anstieg der Dauer ist der primäre Beleg. Position, Rücksprung, unveränderte Dauer und Webhook allein liefern keinen Start. Keine Ausgabe einer vermeintlich sicheren Pause.

Ein zusätzlicher Filter über ungezählte Szenen mit positiver Dauer liefert kumulierte Werte ohne belastbare zeitliche Sortierung. Ein LIMIT allein garantiert keine begrenzte Sucharbeit. Ohne belegten Mehrwert wurde dieser regelmäßige Zusatzscan verworfen. Ein autorisierter Sender kann stattdessen X-Stash-Scene verwenden. Bis zu zehn IDs werden jeweils 30 s beobachtet. Erst ein gültiges Delta nach der Baseline zählt. Die aktive Beobachtung ist auf 64 IDs begrenzt. Bei Überschreitung wird der Zyklus verworfen. Slots bleiben bei Umordnung stabil, zusätzliche Szenen zählen global. Zwei Clients derselben ID zählen einmal.

## 6. Zeit und Wiederanlauf

| Auslöser | Reaktion |
|---|---|
| Erste Sichtung mit plausibler Zählung jünger als 30 s | Restzeit ab der Zählung, keine Verlängerung durch identische Werte |
| Zuwachs | 30 s ab Beobachtung. Fälligkeit zieht den nächsten Poll vor. Nur eine erfolgreiche Bestätigung kann Idle auslösen |
| Sinkender Zähler | Neue Vergleichsbasis, alte Restzeit läuft weiter |
| Signal fehlt | Betroffene Slots zunächst reservieren, nach 20 s freigeben. Ungeklärte Vollständigkeit macht globale Projektion nicht verfügbar |
| Fehler | Unknown ohne Basis, Stale mit Basis, Unavailable bei Transportfehlern. HA blendet nicht belastbare Live-Entitäten aus. Authentifizierung über Reauth |
| Recovery | Nach Fehlerlücke ab 60 s neu baselinen. Eine fehlende Szene verliert ihre gespeicherte Vergleichsbasis nach 120 s. Bei Reload keine Wiederherstellung laufender Zustände |
| Idle | Nach 30 s von P schrittweise auf max(P, 10 s). Bei Fehlern exponentiell ab min(P, 10 s) bis 60 s. Erfolg beendet Backoff |

Die 30 s Nachlauf sind aus dem Webplayer und der [Phasenrechnung](playback-0.8.0.md) abgeleitet. Sie halbieren das alte 60-s-Fenster. Bei P=5 s und 14 s zusätzlichem Verzug erreichen 16 der 20 betrachteten Phasen die 25-s-Grenze, keine erreicht 30 s. Das ist eine Simulation. Der reine Pollanteil an der Erkennung einer sichtbaren Änderung liegt bei Standardwerten nominal bei bis zu fünf Sekunden aktiv und zehn Sekunden im längeren Idle, zusätzlich zu Client- und Netzlatenz.

Gruppen öffnen mit erster Evidenz. Dieselbe ID behält einen Eintrag und bis zu vier letzte Abschnitte. Nur vollständig bestätigte Inaktivität ersetzt die letzte abgeschlossene Gruppe. Bei kurzer Unterbrechung wird eine Lücke markiert. Nach Restore braucht es ein erneutes Delta einer gemeinsamen ID zur Fortsetzung. Eine kalte leere Basis wird mindestens 20 s nachbeobachtet. Bei Zeitrücksprung oder unterbrochener Kontinuität ab 60 s wird der offene Entwurf verworfen. Eine abgebrochene Gruppe bekommt kein erfundenes Ende.

## 7. Vergleich und Messgrenzen

Reproduktion mit Python 3.13, den Paketen aus checks.yml und lokal vorhandenem Tag v0.7.1 über `python tools/benchmark.py`. Eine simulierte Stunde, zehn synthetische Szenen, P=5 s, neue Fortschritte alle zehn Sekunden, keine Netzwerkverzögerung. Die alte Requestzahl folgt aus dem alten Quellcode. Die neue Playback-Anzahl stammt aus dem Engine-Lauf. Statistik ist mit zwölf regulären Zyklen kalkuliert. Ohne Initialisierung, Wiederholungen, Webhooks, Cover und zusätzliche Detailabrufe.

| Metrik | 0.7.1 | 0.8.0 Vollprofil | 0.8.0 schlank |
|---|---:|---:|---:|
| Aktive Entitäten im HA-Test, alter Stand aus Inventar | 43 | 43 | 12 |
| Idle Playback + Statistik pro Stunde | 720 + 108 | 363 + 12 | 363 + 0 |
| Zwei aktive Szenen, Playback + Statistik | 720 + 108 | 720 + 12 | 720 + 0 |
| Idle, potenzielle Playback-Benachrichtigungszyklen | 720 | 1 | 1 |
| Zwei aktive Szenen, unterschiedliche projizierte Datenzyklen mit Vergleich | 720 Benachrichtigungen ohne Vergleich | 360 | 360 |
| JSON-Bytes je Idle-Poll im Fixture | 3793 | 1505 | 1505 |
| JSON-Bytes je Poll mit zwei aktiven Szenen | 3793 | 1740 | 1740 |
| Direkte GETs bei vier gleichzeitigen Abrufen derselben Szene | 4 aus Code | 1 im Test | 1 im Test |

Ein zusätzlicher Detailabruf für zwei IDs umfasst im Fixture 707 JSON-Bytes. Alle Bytewerte umfassen kompakt serialisierte Anfrage und Antwort ohne HTTP-Header und Kompression. Beim ersten Leerlauf fallen drei zusätzliche schnelle Polls gegenüber dem eingeschwungenen Zustand an. Statuswechsel und Bildrevisionen können weitere Updates auslösen.

Lokal gemessen im synthetischen Engine- und History-Lauf mit zwei aktiven Szenen für beide Slotprofile jeweils 93,8 ms Prozess-CPU und 5196 Bytes tracemalloc-Spitze im Messabschnitt. Die Modellgruppe belegte 470 Bytes als JSON mit Hülle, davon 441 Bytes projiziert. Bei fünf aktiven Szenen 863 bzw. 834 Bytes. Die Messung umfasst weder HA noch Bilddecoder oder Netzverkehr. Kein belastbarer CPU- oder RSS-Vergleich zu 0.7.1. Die Gruppenattribute sind über _unrecorded_attributes ausgeschlossen. Listener-Zyklen sind keine State-Events oder Recorder-Zeilen. Reale Datenbankgröße und RSS wurden nicht gemessen.

## 8. Sicherheit und Datenschutz

Der Client folgt keinen Redirects, sendet den API-Key im Header an den konfigurierten Server und meldet Fehlerklassen ohne Serverantwort. Für Bilder wird ausschließlich der bekannte Screenshot-Pfad der validierten numerischen ID am konfigurierten Origin aufgebaut. Der eingehende Querystring dient intern der Revisionsunterscheidung. HA erhält normalisierte JPEG-Daten aus dem Executor. Hidden, unbekannte Modi und fehlgeschlagene Verarbeitung geben keine Bytes aus. Blur skaliert auf maximal 320 Pixel Kantenlänge und filtert danach. Schutzgrenzen sind 10 s, 8 MiB je Bild und 16 Megapixel. Höchstens acht Ergebnisse und 16 MiB Cache je Server, 300 s TTL. Gleiche laufende Abrufe teilen einen Task. Nach Generationswechsel wird das alte Ergebnis verworfen. Ein serverseitig unveränderter Pfad kann bis zum erneuten Abruf veraltet bleiben.

Eine gemeinsame HA-Route prüft Entry, Ladezustand, Aktivierung und den X-Stash-Webhook-Header in konstanter Vergleichszeit. Ein 32-Byte-Zufallswert wird pro Entry erzeugt. Pro zwei Sekunden wird höchstens eine Aktualisierung zugelassen. Die Optionsoberfläche zeigt das Geheimnis zur Einrichtung an. Zugang zum Admin-Dialog und zu Backups absichern. Diagnose exportiert ausschließlich Betriebskennzahlen.

Persistenz erfolgt im privaten HA Store Format 1. Höchstens 256 Szenen pro Gruppe, je 250000 JSON-Bytes für die abgeschlossene und die offene Gruppe und 12000 Bytes für das Gruppenattribut. Bei Überlauf gekürzte Angaben beachten. Strukturänderungen können fünf Sekunden gebündelt werden. Ein offener Verlauf wird bei der nächsten gültigen Abfrage nach 30 s erneut gesichert. Abschluss und normales Entladen sichern direkt. Metadaten liegen lokal im Klartext. Andere Attribute einschließlich Titel können im Recorder stehen. Löschung im Dialog wirkt auf die lokale Gruppenablage. Ein Wiedereinlesen von Last Played aus Stash ist weiterhin möglich.

## 9. Migration und Verbraucher

Die [README](../README.md) beschreibt die erforderlichen Schritte. Aktualisierte Webhook-Sender müssen den neuen Header setzen. Bei mehreren konfigurierten Instanzen ist config_entry_id erforderlich. Identify wird erst nach Auswahl einer vorhandenen Stash-Box und Bestätigung aktiv. Vor Ausführung wird der Endpoint erneut geprüft. Bei nicht erreichbarer oder entfernter Quelle wird abgebrochen. Die Integrationsfreigabe steuert keine unabhängigen Serverjobs.

Vor Baubeginn erneut abgeglichene Stände und Auswirkungen:

* [Prisma 501512c](https://github.com/Levtos/prisma/blob/501512c/src/core_contracts/stash_package.py) verlangt vier verschiedene Player, jeweils HA-State und scene_id. Bei dieser Bindung vier Slots belassen. Weniger Player erfordern separat geänderte Prisma-Verträge.
* [Title Classifier cd220cf](https://github.com/Levtos/Title_classifier/blob/cd220cf/custom_components/title_classifier/runtime.py) kann fremde Titel als aktiv werten. Der Leertext ist nicht generell ausgeschlossen. Vor Umstellung globale und slotweise Filter kontrollieren. Für freie Slots neben aktiven Slots reicht ein globales Online-Signal allein nicht.
* [CMP 1dda263](https://github.com/Levtos/combined_mediaplayers/blob/1dda263/custom_components/combined_media_player/image.py) nutzt die Player-Bildmethode und entity_picture. Ohne separate Bilder steht der geschützte HA-Player-Proxy bereit. Separate Bilder bleiben standardmäßig an.
* Einhornzentrale 3fdf4b6 enthält keine vollständige Belegung der UI-Karten in den Dashboard-Verzeichnissen. Keine Verbraucheränderungen. Die Prüfung deckt Quellverträge und HA-Ausgabe ab, keine Live-Verkabelung.

## 10. Tests und Reproduktion

[CI für Code-Stand 86b7f07](https://github.com/levtos/stash-ha/actions/runs/49044896150) bestand mit 84 Python-Tests und 14 HA-Tests. Die getrennten Prozesse verhindern, dass ältere Smoke-Stubs das echte Framework ersetzen. Lokal bestanden zusätzlich compileall, Ruff und diff check. Die bisherige Erwartung eines Nullwerts bei fehlgeschlagenen Abfragen widerspricht dem bestätigten Vertrag. Sie wurde durch Exception- und Aufrufzahltests ersetzt. Die alten 60-s-Grenztests prüfen jetzt die 30-s-Grenze. Das Service-Fixture prüft auch einen zweiten geladenen Server.

| Umgebung | Befehl |
|---|---|
| Python 3.13, Pins aus [.github/workflows/checks.yml](../.github/workflows/checks.yml) | `python -m pytest -q tests`, `python -m compileall -q custom_components tests ha_tests tools`, `ruff check custom_components tests ha_tests tools` |
| Linux, Python 3.14, pytest-homeassistant-custom-component 0.13.375 mit HA 2026.10.4 | `python -m pytest -q --asyncio-mode=auto ha_tests` |
| Mit graphql-core und öffentlichem GitHub-Zugriff | `python tools/check_schema.py` |
| Offline, mit lokalem v0.7.1-Tag | `python tools/benchmark.py` |

Die HA-Tests prüfen die tatsächliche Entity Registry einschließlich Wechsel 4 → 1 → 4, alle Profile, Optionen, mehrere Entries, Dienstziele, Webhook-View, Reload und Unload, ungültige Antworten, geschützte Player-Bilder, titellose Aktivität, Restore, beschädigte Daten, Löschung sowie unveränderte Projektionen. Stash-Antworten werden simuliert. Der HTTP-Reverse-Proxy gehört nicht zum Fixture.

## 11. Offene Punkte

Das ältere findMovies-Schema wurde ausschließlich simuliert. Reconfigure validiert Zugangsdaten am bisherigen Endpoint. Für einen anderen Server ist ein eigener Entry erforderlich. Ein erkannter Ausfall kann eine Lücke, aber keine tatsächliche Sitzungsgrenze belegen. Ohne Sendersignal können bislang ungezählte Szenen fehlen. Sehr langsam meldende Clients können den Nachlauf überschreiten. Bei ungeklärtem Verbraucherverhalten vorerst das vollständige Profil beibehalten. Keine Bestätigung der installierten Version, privaten Integrationskonfiguration oder der HACS-Sichtbarkeit.

## 12. Live-Abnahme nach gesonderter Freigabe

1. Registry-IDs, Titel-Watcher, vier Prisma-Quellen und Karten vor dem Update lokal sichern. Installiertes Schema und aktiviertes Tracking ohne Medienexport vergleichen.
2. Mit Testinhalten zwei versetzte Starts, dieselbe Szene in zwei Clients, fünf parallele Szenen, kurze Clips, Sprünge, Buffering und Stopps prüfen. Clientzeit, erstes API-Signal und HA-Zeit getrennt messen. Platzhalter darf im Classifier keine Aktivität erzeugen.
3. Verbindung trennen, während einer parallelen Gruppe neu starten und danach fortsetzen. Unverfügbarkeit, Gruppengrenzen, fehlende Doppelzählung, Offline-Historie und Löschung prüfen.
4. Hidden, Blur und Full mit Bild-, Player- und CMP-Ansicht prüfen. Bei defektem Cover, Moduswechsel oder Abmeldung darf kein altes Original sichtbar werden. Browsercache gesondert beachten.
5. Webhook ohne Header, mit altem und mit erneuertem Geheimnis prüfen. Serverauswahl nur mit harmlosen Testaktionen erproben. Kein echter Clean- oder externer Identify-Aufruf für diesen Test erforderlich.
6. Erst nach Prüfung der Bindungen Legacy und Statistik ausschalten. In vergleichbaren Zeitfenstern Request-Zahlen, State-Events, Recorder-Wachstum und HA-Prozessspeicher lokal erfassen. Keine Rohdaten, Tokens oder realen Titel im Issue veröffentlichen.
