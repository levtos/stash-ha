# Changelog

## 0.8.2 - 2026-12-22

- Stash fragt auch im Leerlauf im eingestellten Takt ab, statt nach 30 Sekunden auf 10 Sekunden zu verlangsamen. Beim Standardtakt wird der Start einer Wiedergabe dadurch bis zu 5 Sekunden früher erkannt.
- Bei Verbindungsfehlern verlängern sich die Abstände weiterhin auf bis zu 60 Sekunden.

## 0.8.1 - 2026-12-14

- Die Aktionen „Generate screenshot“ und „Save activity“ zeigen wieder die Serverauswahl und die Szenen-ID. Bei „Save activity“ lässt sich auch die Position in Sekunden eingeben.
- Die Warnungen über doppelte YAML-Schlüssel beim Laden der Aktionsbeschreibungen entfallen.

## 0.8.0 - 2026-12-13

- Neue Icons und Logos für helle und dunkle Oberflächen ersetzen das bisherige Branding. Alle Varianten liegen auch in hoher Auflösung vor.
- Der Aktivitätsnachlauf sinkt von 60 auf 30 Sekunden. Bei Fehlern bleibt der Wiedergabestatus von bestätigter Inaktivität unterscheidbar.
- Neue Installationen starten mit zwei Slots. Bestehende Installationen behalten ihre Entitäten. Für Prisma bitte vier Player beibehalten.
- „Last Played“ enthält die letzte Wiedergabegruppe. Die lokalen Gruppen lassen sich in den Optionen löschen.
- Bibliotheksstatistiken sind optional. Die Bildverarbeitung nutzt einen gemeinsamen Arbeitsspeicher-Cache. Bei einem Fehler im Unschärfemodus bleibt das Original geschützt.
- Vor dem Update bitte die README prüfen. Webhooks benötigen den Header X-Stash-Webhook. Bei mehreren Servern ist config_entry_id erforderlich. Identify braucht eine freigegebene Quelle. Karten mit direkten Bild-URLs und Titelfilter für „Kein Stream aktiv“ prüfen.

## 0.7.1 - 2026-10-25

- Fetch global and per-slot media-player covers through the existing authenticated, NSFW-aware cover helper instead of HA's unauthenticated screenshot fetch.
- Determine the actual MIME type and verify processed image bytes with Pillow in the executor; return no image for empty/inactive sources, hidden mode, invalid data or errors.
- Set media_image_remotely_accessible to false; keep the existing cover-image entity_picture preference and entity identities unchanged.
- Log cover-fetch failures by exception class only, without URLs or exception messages. Remove one pre-existing unused import required for the Ruff check.

## 0.7.0 - 2026-07-06

- Add a full per-slot dashboard package on top of the v0.6.0 slot title sensors
  (reusing the existing sticky `scene_id` → slot mapping; the slot logic is
  unchanged).
- Add per-slot dashboard media players (`media_player.stash_slot_1` …
  `_slot_4`): display-only, `supported_features=0`, no play/pause/seek/volume —
  they never pretend to control the stream. Active slot → `state=playing`,
  title/performers/studio/cover; empty slot → `state=idle`, title
  "Kein Stream aktiv", no cover.
- Add per-slot cover image entities (`image.stash_slot_1_cover` … `_slot_4`);
  empty slots show no image. Cover fetch/NSFW handling is shared with the global
  cover.
- Add per-slot studio, performers, tags and display-text sensors
  (`sensor.stash_slot_N_studio` / `_performers` / `_tags` / `_display_text`).
  Display text is a compact "Title — Studio" line.
- Slot title sensors now show the fixed placeholder "Kein Stream aktiv" for empty
  slots instead of None/"Unbekannt" (meant for the Title Classifier ignore
  list). Title sensors also expose `tags` now.
- The global `media_player.stash`, the global cover image, Currently Playing and
  Active Streams are unchanged. No media player control, no collage yet.

## 0.6.0 - 2026-07-06

- Add fixed Stash slot title sensors (`sensor.stash_slot_1_title` …
  `sensor.stash_slot_4_title`) for multiple simultaneously-active scenes.
- Enables the Title Classifier to watch each active stream as a separate source
  (one observable entity state per slot).
- Uses a sticky `scene_id` → slot mapping so a scene keeps its slot until it
  stops; scene reordering (last_played_at) never moves an existing slot (no
  flapping). New scenes take the lowest free slot; more than four active scenes
  fill only the four slots (no crash, no dynamic entities).
- Empty slots report no title (`native_value = None`) instead of an idle string,
  so no bogus `idle` catalog entry is created.
- Each slot exposes scene attributes when occupied (scene_id, title, cover_url,
  studio, performers, last_played_at, resume_time).
- Currently Playing, Active Streams, the cover image and the media player are
  unchanged; no media player redesign yet.

## 0.5.1 - 2026-07-06

- Fix: the Currently Playing sensor no longer joins multiple active Stash scene
  titles into a combined `A | B` state; it now reports the most-recently-active
  single title.
- Keeps the separate title/scene data available in the sensor attributes
  (`titles`, `scene_ids`, `count`).
- Prevents Title Classifier from storing combined `A | B` catalog entries.
- First public `0.x` release of the standalone `stash_ha` integration: lands the
  reviewable baseline and removes the superseded `stash_player` legacy.

## 0.5.0 - 2026-05-27

- Extracted `stash_ha` from `bennis_toolbox/modules/stash_ha/` into this standalone HACS repository.
- Switched Home Assistant domain, services, webhook path, and unique ID helpers to `stash_ha`.
- Added standalone config flow, platform setup files, service metadata, README, and tests.
