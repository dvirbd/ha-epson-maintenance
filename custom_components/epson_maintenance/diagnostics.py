"""Only non-identifying capability/status metadata; no hosts, pins or job IDs."""


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = entry.runtime_data
    return {
        "profile": entry.data["profile"],
        "model_family": "L3250",
        "printer_available": runtime.engine.online,
        "pending_job": bool(runtime.engine.state.get("active")),
        "pending_phase": runtime.engine.state.get("active", {}).get("phase"),
        "counter_status": runtime.engine.state.get("counter_status", "unknown"),
    }
