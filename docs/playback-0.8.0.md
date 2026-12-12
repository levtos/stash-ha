# Stash HA 0.8.0 – Entwurf zur Prüfung

[Auftrag #39](https://github.com/Levtos/stash-ha/issues/39) · Stand v0.7.1 `d8d1031` · Designphase. Dieser Text beschreibt die geplante Änderung. Erst nach Claude-Review und Bennis Go im Issue beginnt der Build. Merge und Release erfordern separate Freigabe. Keine Installation oder Live-Abnahme.

## Ergebnis der Voranalyse

Die größte Unsicherheit liegt vor dem ersten Poll. Stash zählt Wiedergabedauer und aktualisiert den Zeitpunkt der letzten Zählung über getrennte Vorgänge. Auch schnelleres Polling kann eine Szene außerhalb der Kandidatenliste übersehen. Wir wollen deshalb die Herkunft jedes Hinweises festhalten, nur überprüfbare Aktivität ausgeben und Ausfälle sichtbar machen. Vorrang haben außerdem die Bildpfade und die Auswahl genau eines Servers bei Schreibzugriffen.

### Bestand und Verbraucher

[Issue #33](https://github.com/Levtos/stash-ha/issues/33) verlangt den Metadatenvertrag der installierten Version. Das Duplikat #31 liefert kein Schema. [#37](https://github.com/Levtos/stash-ha/issues/37) und [PR #38](https://github.com/Levtos/stash-ha/pull/38) führten den authentifizierten Player-Abruf und MIME-Prüfung ein. Die gemeinsame Hilfsfunktion kann bei Blur-Fehlern weiterhin Originalbytes zurückgeben. Die folgenden Befunde stammen aus dem Quellcode, ohne private Mediendaten oder Live-Zugriff.

| Bereich | Vertrag aus const.py und entities.py |
|---|---|
| Domain und IDs | `stash_ha`, Unique-ID `stash_ha_<entry_id>_<suffix>`. Keine Umbenennung oder neue Registry-Einträge für vorhandene Entitäten. |
| Bibliothek | `{scenes,movies,performers,studios,tags,images,galleries,markers}_count`, `version` |
| Global | `active_streams`, `currently_playing` mit titles, scene_ids, count, `last_played_title` mit stash_scene_id, studio, performers, last_played_at, screenshot, `last_played_at`, `cover`, `player` |
| Player | Titel, Künstler, Studio, ID, Dauer, Position, entity_picture, active_stream_count, is_streaming, active_titles, stash_scene_id, stash_url, stash_rating, stash_tags, stash_studio, stash_resolution, stash_play_count, stash_last_played_at |
| Je Slot 1–4 | `slot_<n>_{title,studio,performers,tags,display_text,cover,player}`. slot und scene_id, bei belegtem Titel und Player zusätzlich title, studio, performers, tags, cover_url, last_played_at, resume_time |
| Eintrag | url, api_key, übernommene _module_id. Optionen player_name, poll_interval (2–300 s, Standard 5), use_webhook (aus), nsfw_mode (blur). HA stellt HTTP, aiohttp, voluptuous und Pillow bereit. Keine neue Laufzeitabhängigkeit vorgesehen. |

Damit bleiben 33 Sensoren, fünf Bilder und fünf Player pro Server. Das oberste aktive Element liefert genau einen Titel, auch bei Overflow. Listen bleiben Attribute. `Kein Stream aktiv` bleibt für freie Slots und bestehende titellose Fallbacks erhalten. Fehlender Titel darf den Aktivitätszähler nicht senken. Keine Änderung der Classifier-Regeln. Die Zuordnung zu konkreten Classifier-Quellen und Dashboard-Karten ist installationsabhängig. Die lokale Einhornzentrale-Dokumentation (846ccd5) nennt die Integration, belegt aber keine vollständige Kartenbelegung. Der [CMP-Bildcode](https://github.com/Levtos/combined_mediaplayers/blob/160ad16/custom_components/combined_media_player/image.py) unterscheidet absolute und relative Bildpfade. Deshalb müssen Verbraucher mit relativen HA-Bildern und einem fehlenden Bild getestet werden. Kein Eingriff in CMP, Classifier oder Dashboards.

## GraphQL und Architekturwahl

Referenz ist die veröffentlichte Stash-Version [v0.32.0](https://github.com/stashapp/stash/releases/tag/v0.32.0). Das installierte Schema bleibt offen. Beim Build Schema-Fixture aus öffentlichen Quellen gegen tatsächliche Dokumente prüfen, bei Live-Abnahme nur Feldnamen, Typen und Fähigkeiten vergleichen.

* [Scene](https://github.com/stashapp/stash/blob/v0.32.0/graphql/schema/types/scene.graphql) führt nullable play_duration und resume_time als Float sowie last_played_at als Time der letzten Play-Count-Änderung. [SaveActivity](https://github.com/stashapp/stash/blob/v0.32.0/pkg/sqlite/scene.go) addiert playDuration und setzt optional resume_time. Es aktualisiert dabei last_played_at nicht direkt. Positionssprünge und Nullposition beweisen weder Start noch Ende.
* Der [Webplayer](https://github.com/stashapp/stash/blob/v0.32.0/ui/v2.5/src/components/ScenePlayer/track-activity.ts) zählt bei aktiviertem Tracking in Sekundenschritten und sendet alle zehn gezählten Sekunden sowie bei Stopps einschließlich Buffering, Pause und Ende. Der Play Count folgt einem Mindestanteil. Fremdclients, deaktiviertes Tracking oder sehr kurze Clips können abweichen.
* [Subscription](https://github.com/stashapp/stash/blob/v0.32.0/graphql/schema/schema.graphql) liefert Jobs, Logs und Scanabschluss. Im [Hook-Katalog](https://github.com/stashapp/stash/blob/v0.32.0/pkg/plugin/hook/hooks.go) steht Scene.Update.Post. Der [Resolver](https://github.com/stashapp/stash/blob/v0.32.0/internal/api/resolver_mutation_scene.go) ruft bei SceneSaveActivity keinen solchen Hook auf. Ein automatischer POST nach jeder Speicherung ist unbelegt. Clientseitige Video.js-Ereignisse sind lokal und keine garantierte Server-API.

| Variante | Nutzen | Grenze und Wahl |
|---|---|---|
| A GraphQL | Ohne Zusatzkomponente, auch nach HA-Neustart verfügbar | Basis. Aggregierte Zähler, keine Session-ID, begrenzte Kandidaten |
| B Client-Events | Ein instrumentierter Client könnte echte Pause und Session melden | Unvollständige Clientabdeckung, fehlender Standard für Zustellung und Reihenfolge. Kein Pflichtplugin |
| C Events plus Polling | Signierte bzw. authentifizierte Hinweise können die nächste Abfrage vorziehen | Optionaler Refresh auf A. Payload ändert nie direkt den Player. Kein erfundener Eventfeed |

### Abfragen und Fehlergrenzen

1. Serverfähigkeit pro Entry und Version merken. Acht count-Felder aus findScenes, findGroups, findPerformers, findStudios, findTags, findImages, findGalleries, findSceneMarkers und version.version in einem Dokument. Nur bei eindeutig fehlendem findGroups einmal findMovies probieren. Bei Versionswechsel oder Schemaabweichung neu bestimmen. Kein Fallback bei Transportfehlern. Fehler eines Statistikfelds dürfen Playback nicht blockieren. Erstaufbau bei gültigem Playback auch mit vorübergehend fehlenden Statistiken ermöglichen.
2. Dynamisch findScenes mit last_played_at NOT_NULL, absteigend, zunächst zehn IDs samt play_duration, last_played_at, resume_time, play_count. Bekannte aktive IDs außerhalb der Liste gezielt nachladen, soweit findScenes(ids:) verfügbar. Eine größere Liste allein löst das Problem bislang ungezählter Szenen nicht. Unbekannte, nie gezählte Szenen bleiben eine ausdrückliche Grenze. Keine Vollbibliotheks-Scans.
3. Für neue aktive IDs und die letzte Szene gesammelt title, rating100, paths.screenshot, performers.name, tags.name, studio.name und files.{duration,width,height} laden. Größe wird nicht projiziert. Zusammenführung über ID, nie über Listenposition. Metadaten nach einem Bibliothekszyklus erneuern, bei erfolgreicher Mutation gezielt verwerfen. Bei fehlenden Feldern nur betroffene Werte unbekannt lassen. Niemals Metadaten eines Vorgängers übernehmen.
4. HTTP-Status, JSON-Hülle, errors samt path, Nullwerte und Typen prüfen. Unzuordenbare Teilfehler verwerfen den betroffenen Snapshot atomar. Nur eine erfolgreiche leere Liste ist leer. Doppelte IDs, negative oder nicht endliche Dauer, fehlerhafte Zeitangaben und fehlende Messwerte dürfen keinen künstlichen Delta-Start erzeugen. Authentifizierungsfehler lösen Reauth aus. Timeout, Netzwerk, Schemafehler und abgelehnte Mutation getrennt behandeln. Keine Rohantworten oder URL-haltige Exception-Ketten loggen.

## Deterministische Playback Engine

Eingaben sind ein validierter Snapshot pro Server, monotone Zeit für Fristen und UTC für die Prüfung fremder Zeitstempel. Ausgabe sind unveränderliche Projektionen und getrennte interne Signale. Schlüssel ist die Scene-ID pro Entry. Mehrere Clients derselben Szene zählen einmal. Die Engine verarbeitet genau eine Abfragegeneration gleichzeitig. Ein Reload verwirft ausstehende Resultate der alten Generation.

| Eingang | Übergang und HA-Projektion |
|---|---|
| Erste Beobachtung | Baseline setzen. Nur bei plausibler letzter Zählung mit Alter in [0,30 s) vorläufig Active, als abgeleitet markieren. Sonst Idle bei vollständiger, auswertbarer Beobachtung. |
| Positives Delta bei zusammenhängenden Stichproben | Active, Frist ab Beobachtung erneuern. Erneutes Delta nach Ablauf bedeutet neue Aktivität. Player playing. Keine Aussage über die Zahl der Sessions. |
| Nur Position geändert oder unverändert | Frist läuft weiter. Bei 60 s ohne Beleg und gültiger Abfrage Idle, Player idle. Pause, Seek und Ende bleiben ununterscheidbar. |
| Zähler sinkt | Alte Vergleichsbasis löschen, neuen Wert als Basis speichern. Kein positives Delta und keine Fristverlängerung. |
| ID fehlt zeitweise | Slot bis zur Klärung reservieren, fehlende Daten nachfragen. Ohne gültige Folgebeobachtung Stale, keine Verlängerung durch Cache. Nach Frist und erfolgreicher Bestätigung der Abwesenheit freigeben. |
| Ungültige Messung | Unknown ohne gültigen Vorgänger, sonst Stale. Keine Nullzählung. HA-Zustand unbekannt bzw. bei veraltetem Snapshot nicht verfügbar. |
| Netzwerk oder Auth fehlt | Unavailable, HA unavailable. Letzte gültige Daten nur intern halten. Keine Cover ausliefern. |
| Recovery | Nach Lücke ab 60 s oder Serverwechsel neu baselinen, kein historisches Delta nachspielen. Bei kürzerer Lücke Restfrist verwenden, aktuelle Fortschritte neu bewerten. Erfolgreicher Snapshot beendet den Backoff. |

Bei gemischter Qualität gültige Szenen weiterführen. Den Gesamtzähler bei ungeklärter Vollständigkeit als unbekannt kennzeichnen. Keine eigenen Media-Player-Zustände. Neben quality im Diagnosepfad die Ursache unterscheiden, etwa frische Zählung, Delta oder fehlende Metadaten. Freie Slots nach aufsteigender Nummer vergeben, bestehende Zuordnung vor Neuzugängen schützen, bei gleicher Zeit stabil nach ID sortieren. Overflow zählt global. Verwaiste Historie nach zwei Fristen entfernen und in der Größe begrenzen. Keine persistente Historie.

### Taktvorschlag für das Review

Die 60 s Restfrist und 30 s Erstfenster bleiben zunächst als Kompatibilitätswerte für sechs bzw. drei Webplayer-Intervalle. Das kann kurze Aktivität deutlich zu lange anzeigen. Eine Verkürzung verlangt Tests mit anderen Clients. Der konfigurierte Takt P bleibt aktiv und während einer weiteren Restfrist nach Aktivität erhalten. Danach pro Schritt verdoppeln bis max(P, 10 s). Bei P ≥ 10 s keine zusätzliche Idle-Verzögerung. Ein gültiger Hinweis zieht einen Refresh vor, ohne den regulären Poll dauerhaft zu verdrängen. Fehlerfolge ab min(P, 10 s) exponentiell bis 60 s, damit mindestens ein Wiederanlaufversuch je Restfrist stattfindet. Authentifizierungsfehler gehen in den HA-Reauth-Pfad. Keine parallelen Retry-Timer.

Bei P = 5 s erhöht sich der maximale reine Pollanteil im langen Idle für dauerhaft sichtbare Änderungen von etwa 5 auf 10 s, zuzüglich Laufzeit und Scheduling. Bei einem bereits beobachteten Kandidaten kommen je nach Trigger bis zu zehn gezählte Sekunden des Webplayers hinzu. Für ungezählte oder verdrängte Szenen existiert keine allgemeine Latenzgarantie. Im Test kurze Wiedergaben über alle Pollphasen vergleichen. Bei zusätzlichen systematischen Ausfällen den Idle-Takt auf P begrenzen.

## Sicherheits- und Migrationsvertrag

### Cover

Heute können Fehler in _blur_image_bytes und _fetch_cover_bytes das Original liefern. Direkte URL-Attribute und entity_picture-Fallbacks umgehen die Bildprüfung. Vier Abrufstellen für dieselbe Szene teilen keinen Cache. Ein globaler Cache könnte Daten zwischen Entries vermischen.

* Eine Instanz pro Entry für Bild- und Player-Entitäten. Nur HTTP(S) zum geprüften konfigurierten Origin, keine Userinfo, Fragmente, fremden Ziele oder Redirects. Stash-interne Hostnamen nur durch kontrollierten Pfadaufbau am konfigurierten Origin ersetzen. Keine Schlüssel in URLs. Zugangsdaten ausschließlich als Header. Auch GraphQL folgt keinen Redirects.
* Hidden und unbekannter Modus beenden vor dem Netzwerkzugriff. Blur liefert ausschließlich erfolgreich neu kodierte, unscharfe Pixel ohne Metadaten. Full liefert nur validierte Bilddaten. Bei Fehler, Moduswechsel oder veralteter Generation kein Bild. MIME aus überprüften Bytes, HTML und widersprüchliche Bildtypen ablehnen. Pillow inklusive Decode, Prüfung, Blur und Encode in den Executor. Keine ungeprüfte Ausgabe bei fehlender Bibliothek.
* Startbudgets für Tests sind 10 s Gesamtzeit wie beim Transport, 8 MiB gestreamte Daten, 16 Megapixel und ein Decode gleichzeitig pro Entry (RGBA bereits rund 64 MB vor Kopien). LRU bis acht Ergebnisse und insgesamt 16 MiB, TTL 300 s wie der Metadatenzyklus. Fünf sichtbare Bildentitäten passen bei üblichen kleinen Covern hinein. Oversize ablehnen bzw. validierte große Ergebnisse außerhalb des Cache-Budgets nicht speichern. Unter Last Spitzen messen.
* Schlüssel aus Szene, internem Bildpfad samt gültiger Revision und Modus. Gleichzeitige Abrufe zusammenfassen. Bei geändertem Pfad, neuem Screenshot, Ablauf, Reload oder Moduswechsel invalidieren, auch HA-Bildzeitstempel aktualisieren. Späte Downloads dürfen keinen alten Inhalt wieder einsetzen. Keine Dateien. Bereits extern gespeicherte Bilder lassen sich damit nicht zurückrufen.
* cover_url und screenshot als Schlüssel erhalten, nur geschützte HA-Projektion oder null. Kein Rückfall auf Stash-URLs über media_image_url oder entity_picture. Relative HA-Proxypfade nur im vorgesehenen Bildattribut, keine Zugriffstokens in Zusatzattributen. Bestehende Karten mit direkter URL auf die Bildentität umstellen. stash_url bleibt ein bereinigter Szenenlink ohne Zugangsdaten. Titel und Namen bleiben für berechtigte HA-Nutzer und ggf. Recorder sichtbar.

### Webhook und Services

* Bisher unauthentifizierte View pro Setup. Künftig eine gemeinsame Route unter dem bisherigen Pfad `/api/stash_ha/stash_ha/webhook/<entry_id>` mit Lookup ausschließlich geladener, aktivierter Entries. Pro Eintrag 32 kryptographisch zufällige Bytes URL-sicher kodieren und als Geheimnis dauerhaft in Entry-Daten speichern. Bestehende aktivierte Entries einmalig migrieren, ohne bei jedem Reload neu zu würfeln. Nur über einen geschützten Einrichtungsdialog bereitstellen, Rotation explizit auslösen. Keine Ausgabe in Logs, Diagnosen, Attributen oder URL.
* Sender auf TLS und `Authorization: Bearer <Geheimnis>` umstellen. Bis dahin läuft Polling weiter, alte Aufrufe werden verworfen. Vor Implementierung im echten HA-HTTP-Test prüfen, ob der HA-Middlewarepfad den Header für die eigene View durchreicht. Bei Konflikt eigenen Header verwenden und Migrationsanleitung entsprechend festlegen. Vergleich in konstanter Zeit. Kein JSON nötig. Pro Entry höchstens ein vorgezogener Refresh je zwei Sekunden entsprechend dem Mindestpoll, laufende Abfragen zusammenfassen. Unload entfernt Routing-Ziel und Tasks.
* Alle sieben Services erhalten optional config_entry_id. Bei mehreren konfigurierten Servern ist die Auswahl Pflicht, auch wenn nur einer geladen ist. Unbekannte, fremde oder ungeladene Ziele ablehnen. Vorhandene Automationen mit mehreren Einträgen um das Ziel ergänzen. Keine automatische Wiederholung von Schreibvorgängen. Ein Job-ID-Ergebnis bestätigt die Annahme, nicht den Abschluss.
* metadata_scan, metadata_clean, metadata_generate und metadata_auto_tag nutzen die jeweiligen Stash-Mutationen mit validiertem Input. Bei metadata_clean bisherigen Umfang vor Freigabe mit einem isolierten Fixture prüfen. Kein echter Bereinigungslauf. generate_screenshot nutzt sceneGenerateScreenshot(id: ID!), save_activity nutzt sceneSaveActivity(id: ID!, resume_time: Float). Eingaben als Variablen senden, Position endlich und nicht negativ, false, null oder GraphQL-Fehler als HA-Servicefehler melden. Nur den Ziel-Entry aktualisieren.
* metadata_identify bleibt registriert. Festes externes Ziel entfernen. Standard nach Upgrade und Neuinstallation ist aus. In den Optionen nach bewusstem Öffnen der Quellenauswahl ausschließlich `configuration { general { stashBoxes { name endpoint } } }` abfragen. Keine Schlüssel, keine ganze Konfiguration. Gewählte Quelle an den explizit bestätigten Endpoint binden, niemals an einen veränderlichen Index. Vor Ausführung erneut prüfen. Bei fehlender Fähigkeit, entfernter Quelle, geändertem Server oder abweichender Adresse abbrechen und neue Freigabe verlangen. Keine automatische Ersatzquelle.
* Die dauerhafte Freigabe nennt Ziel und mögliche Übermittlung von Mediendaten durch Stash. Widerruf in den Optionen. Ohne Freigabe keine Identify-Mutation. Mit Freigabe genau eine Quelle in `metadataIdentify(input: $input)` über `IdentifyMetadataInput.sources[].source.stash_box_endpoint`. Keine Bestätigung je Aufruf. Stash-eigene unabhängige Jobs und Plugins liegen außerhalb der Kontrolle dieser Integration. Siehe [Konfiguration](https://github.com/stashapp/stash/blob/v0.32.0/graphql/schema/types/config.graphql), [Metadaten](https://github.com/stashapp/stash/blob/v0.32.0/graphql/schema/types/metadata.graphql) und [Scraper](https://github.com/stashapp/stash/blob/v0.32.0/graphql/schema/types/scraper.graphql).

## HA-Struktur und Prüfplan nach Go

[Typisierte Laufzeitdaten](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/runtime-data/) bündeln Client, Koordinatoren, Cache und Abmeldefunktionen. Die globale Runtime-Kopie aus dem Umbrella-Modul entfällt nach Migration aller Aufrufer. Setup-Fehler, Reload und Unload räumen auch Listener und laufende Tasks auf. Auth-Fehler nicht pauschal in ConfigEntryNotReady umwandeln. Reauth behält die Identität. Reconfigure validiert URL und Duplikate, sendet alte Schlüssel nie automatisch an einen neuen Host. Optionen, deutsche und englische Texte, Servicebeschreibungen und Diagnose-Whitelist gemeinsam testen. Keine Diagnosen mit IDs, Adressen, Medien, Schlüsseln oder freien Fehlermeldungen.

[Coordinator-Vergleich](https://developers.home-assistant.io/docs/integration_fetching_data/) mit always_update=False und getrennten internen Timern. Gleichheit muss alle sichtbaren Werte einschließlich Verfügbarkeit und Bildrevision abdecken. Position nur bei echter Änderung aktualisieren. Gemeinsame Szenenprojektion einmal berechnen. Sensorbeschreibungen für wiederholte Zähler, separate Bild- und Player-Module, HA-freie Engine. Keine neuen standardmäßig aktiven Diagnoseentitäten. Die Beibehaltung der Attribute begrenzt mögliche Recorder-Einsparungen.

### Baseline und Messdesign

| Kennzahl | 0.7.1 | Entwurfsziel 0.8.0 |
|---|---|---|
| Stetiger Betrieb pro Stunde, P = 5 s | 720 Playback + 12 × 9 Statistik = 828 HTTP-Requests, mit Movies-Fallback 840 | 720 + 12 = 732 aktiv oder 360 + 12 = 372 langes Idle, jeweils plus Detail-, Capability- und Zusatzabrufe |
| Identische Playback-Snapshots | Bis 34 Listener-Aufrufe je Poll bei vollständig aktivierten Entities | Keine Benachrichtigung für gleiche Projektion bei unveränderter Verfügbarkeit |
| Deckungsgleiche Abrufe global und Slot, je Bild und Player | Vier unabhängige GETs bei vier direkten Methodenaufrufen | Ein GET innerhalb gültiger Cachegeneration |
| Ungültige findScenes-Antwort | Fehlender Pfad kann als leere Liste erscheinen | Unknown, Stale oder Unavailable, keine simulierte Beendigung |

Alle Tabellenwerte sind aus Code und Intervallen errechnet, ohne Start, Laufzeit, Webhooks oder Fehler. Keine gemessenen Einsparungen. Listener sind keine Recorder-Schreibvorgänge. Lokal auf v0.7.1 mit Python 3.13 und den Pins aus checks.yml gemessen: 65 Tests bestanden in 0,24 s mit pytest-Cache-Schreibwarnung. Ruff und compileall erfolgreich. Die Smoke-Tests verwenden HA-Ersatzobjekte. Der bisherige Test auf Null bei zwei fehlgeschlagenen Movie-Abfragen und Fan-out-Tests verlangen überholtes Verhalten. Im Build durch strengere Fehler- und Zielprüfungen mit Verweis auf #39 ersetzen, keine Abdeckung streichen.

1. Dieselben synthetischen Sequenzen gegen beide Versionen abspielen. Je ein Stundenlauf Idle, aktive Szene, vier Slots plus Overflow, Reset, Reconnect und kurzer Clip an jeder Sekunde des Idle-Rasters. Zeit bis erste Beobachtung getrennt von Zeit bis HA-Projektion ausweisen. Verpasste Starts, falsche Starts und Nachlauf protokollieren.
2. HTTP-Zähler und serialisierte Request- und Response-Bytes am Testserver messen. Kompression separat ausweisen. Listener, HA-State-Events und Recorder-Einträge separat zählen. CPU-Zeit, RSS-Spitze einschließlich Pillow und Cache-Hit-Rate auf identischer Plattform messen. Simulation und Live-Werte getrennt berichten.
3. Isoliert mit kontrollierter Uhr Grenzwerte 29/30 und 59/60 s, Zeitversatz, rückwärts springende Uhr, ungültige Daten, Reorder, zwei Clients derselben Szene und verlorene IDs prüfen. GraphQL-Teilantworten und Fallback exakt einmal, Auth, Timeout und Negativantworten bei Mutationen testen.
4. Linux-CI mit echtem HA-Testframework zusätzlich zu tests, compileall und Ruff. Zwei MockConfigEntries, Plattformsetup, Registry-IDs, Reconfigure, Reauth, wiederholte Reloads, Unload bei laufendem Download, Webhook-Auth und Rotation, Burst, Diagnose-Redaktion, alle Services und verweigertes Identify ohne Opt-in prüfen. Für alle vier Bildpfade versteckt, unscharf, voll, defekte Bytes, HTML, Redirect, Übergröße, fehlendes Pillow, TTL, paralleler Abruf und Moduswechsel während Decode.
5. Erst nach separater Freigabe und durch Benni mit Testmedien die installierte Schemafähigkeit, Tracking-Einstellung, kurze und parallele Wiedergabe, Pause, HA- und Stash-Neustart, Netztrennung, CMP, Classifier und vier Dashboard-Slots prüfen. Keine echten destruktiven Jobs oder externe Identifikation als Smoke-Test.

### Reviewfragen und Übergabe

Bitte insbesondere das Zeitfenster bei fehlendem Play Count, die Darstellung teilweise unbekannter Slots, die Grenzen des Cache und den sicheren Übergabekanal für das Webhook-Geheimnis prüfen. Für die HA-Testversion die unterstützte Core-Version vor dem Build festlegen. Das installierte Schema, das reale Dashboard, CPU, RSS, Recorder und 0.8.0-Laufzeitwerte sind offen.

Nach Review und Go zuerst Transport und Serviceziele, dann Engine und Koordinatoren, Bildpfade, Lifecycle und Flows in getrennten Commits umsetzen. Tests je Paket ergänzen. Manifest, README, Changelog und Abschlussbericht erst mit dem Build aktualisieren. Kein Tag aus diesem Dokumentationsstand.
