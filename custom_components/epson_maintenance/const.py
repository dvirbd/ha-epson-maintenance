"""Integration constants; no installation-specific configuration."""

DOMAIN = "epson_maintenance"
VERSION = "0.2.0"
PLATFORMS = ["sensor", "binary_sensor", "button", "switch", "number", "time", "select"]
DEFAULTS = {
    "enabled": False,
    "interval_days": 7,
    "poll_interval_minutes": 60,
    "print_time": "12:00:00",
    "page_type": "notes",
    "notify_failures": True,
    "notify_overdue": True,
    "overdue_days": 14,
    "notify_service": "persistent_only",
}
