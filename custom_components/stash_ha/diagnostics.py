"""Allowlist operational metrics. Never export connection or scene data."""


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = entry.runtime_data
    pb = runtime.playback
    return {
        "quality": pb.engine.quality,
        "interval": pb.engine.interval,
        "failures": pb.engine.failed,
        "slots": pb.engine.slots,
        "statistics": runtime.library is not None,
        "storage_error": pb.history.error,
        "cache_entries": len(pb.covers.cache),
        "group_query": runtime.client.groups,
    }
