# Stash HA 0.8.2

Home Assistant custom integration for local Stash servers. Add **Stash HA** in Devices & services, enter the server URL (with or without /graphql) and optional API key. Use a trusted HTTPS endpoint without embedded credentials or query parameters. The display-only player infers recent activity. It cannot control playback or prove a pause, a stop or a client session.

## Upgrade from 0.7.1

* Existing entries keep four dashboard slots, separate images, library statistics and legacy metadata sensors by default. Existing unique IDs remain stable. New entries start with two slots and twelve entities. The options dialog lists affected entities before changes. A disabled entity in the registry stays disabled.
* Keep four slot players for a Prisma package bound to four player states and scene_id attributes. Check all dashboard, Combined Media Player and Title Classifier bindings before reducing slots or disabling sensors. The player supplies studio, performers, tags and display_text. Use the protected HA picture or player image API instead of cover_url or screenshot. Those raw URL attributes now return null.
* Currently Playing and free slot titles read **Kein Stream aktiv** on verified idle. An occupied slot without a title returns unknown. Exclude the placeholder from title watchers. Test one occupied and one free slot together. A global online gate alone cannot protect an empty slot while another plays.
* Webhooks now require a secret. Open Options, enable the webhook, continue to confirmation, copy the secret privately and confirm. Existing enabled entries receive a generated secret on setup. Configure the sender to POST over TLS to `/api/stash_ha/stash_ha/webhook/<entry_id>` with header `X-Stash-Webhook`. Never include the secret in a URL. Rotate in Options and update the sender. Disable header logging at the sender and proxy. The optional numeric `X-Stash-Scene` header requests observation of an otherwise undiscovered scene for 30 seconds. The request supplies no trusted playback state. At most one accepted refresh per entry every two seconds. Polling continues without a sender.
* With multiple configured entries, specify `config_entry_id` on every action, including when another entry is offline. No fan-out. Reconfigure credentials for the existing endpoint. Use a separate entry for a different endpoint so secrets and history never move to another server.

## Services

Use domain `stash_ha`. Metadata actions start jobs. Acceptance does not confirm job completion. Check Stash before manually retrying a timed-out write.

| Action | Inputs and impact |
|---|---|
| metadata_scan | Scan configured library |
| metadata_clean | Destructive cleanup, dry run off. Verify paths and backups first |
| metadata_generate | Generate configured metadata |
| metadata_auto_tag | Run server auto-tagging |
| metadata_identify | Disabled by default. Select a configured Stash Box in Options and explicitly approve sending media metadata to that endpoint. Uncheck and confirm to revoke. Changed or missing sources fail closed |
| generate_screenshot | scene_id, refreshes the selected entry |
| save_activity | scene_id and nonnegative finite position in seconds. Position changes alone do not prove playback |

Older umbrella service calls under `bennis_toolbox.stash_ha_*` still require manual migration.

## Privacy and history

Choose hidden, blur (default) or full. Hidden does not fetch pictures. Failure never returns an unprocessed original. The shared per-entry cover cache is memory-only. The privacy setting protects images. Titles, metadata and local scene links remain visible to users allowed to read HA states.

Last Played retains a single title and exposes the latest completed observation group under `last_playback_group`. Timestamps inside the group are UTC Unix seconds. One scene can have several observed intervals. Group overlap includes a 30-second grace window. Scene count is not session count. Truncation signals a lower bound or omitted details.

HA private storage retains one completed group and at most one open checkpoint per server. This can include titles, performers and viewing times in local plaintext and backups. Clear the groups through Options or remove the entry. This does not erase Stash data, independent HA state history or backups. Fresh observations can create a new group. No image bytes or credentials are written to group storage.

See the [technical report and verification guide](docs/report-0.8.0.md) and [reviewed design](docs/playback-0.8.0.md).
