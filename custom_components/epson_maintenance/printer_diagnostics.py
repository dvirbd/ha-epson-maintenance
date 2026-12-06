"""Parse optional printer-wide diagnostics from an existing IPP response."""

from .protocol import first


def extract_diagnostics(attrs, now, previous=None):
    state = {3: "idle", 4: "printing", 5: "stopped"}.get(first(attrs, "printer-state"))
    uptime = first(attrs, "printer-up-time")
    boot = None
    if type(uptime) is int and 0 <= uptime <= now:
        boot = now - uptime
        previous_boot = (previous or {}).get("boot_timestamp")
        if previous_boot is not None and abs(boot - previous_boot) <= 5:
            boot = previous_boot
    return {"printer_state": state, "boot_timestamp": boot, "sampled_at": now}
