"""Native counter, timestamp, maintenance and status sensors."""

from datetime import datetime, timezone

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.util import dt as dt_util

from .entity import EpsonEntity

COUNTERS = ("color_pages", "black_pages", "maintenance_pages")
TIMES = ("last_color_print", "last_maintenance", "next_maintenance")
KEYS = COUNTERS + TIMES + ("days_since_color_print", "status", "counter_status")


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(EpsonSensor(entry.runtime_data, key) for key in KEYS)


class EpsonSensor(EpsonEntity, SensorEntity):
    def __init__(self, runtime, key):
        super().__init__(runtime, key)
        if key in COUNTERS:
            self._attr_native_unit_of_measurement = "pages"
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        elif key in TIMES:
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        elif key == "days_since_color_print":
            self._attr_native_unit_of_measurement = "d"
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self):
        if self.key in ("color_pages", "black_pages"):
            return self.runtime.engine.online
        return True

    @property
    def native_value(self):
        engine = self.runtime.engine
        state = engine.state
        if self.key in ("color_pages", "black_pages"):
            return state.get("counters", {}).get("color" if self.key == "color_pages" else "black")
        if self.key == "next_maintenance":
            return engine.next_print(dt_util.now())
        if self.key in ("last_color_print", "last_maintenance"):
            stamp = state.get(self.key)
            return datetime.fromtimestamp(stamp, timezone.utc) if stamp else None
        if self.key == "days_since_color_print":
            stamp = state.get("last_color_print")
            return round(max(0, engine.clock() - stamp) / 86400, 3) if stamp else None
        if self.key == "maintenance_pages":
            return state["maintenance_pages"]
        return state.get(self.key, "idle" if self.key == "status" else "unknown")

    @property
    def extra_state_attributes(self):
        if self.key in ("color_pages", "black_pages", "counter_status"):
            engine = self.runtime.engine
            stamp = engine.state.get("counter_observed_at")
            return {
                "last_valid_sample": datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                if stamp
                else None,
                "poll_interval_minutes": engine.config["poll_interval_minutes"],
            }
        if self.key == "next_maintenance":
            return {"automatic_enabled": self.runtime.engine.config["enabled"]}
        if self.key == "status":
            active = self.runtime.engine.state.get("active")
            last_job = self.runtime.engine.state.get("last_job", {})
            return {
                "pending_job": bool(active),
                "pending_phase": active["phase"] if active else None,
                "last_completed_job_id": last_job.get("id"),
                "last_completed_pages": last_job.get("completed_pages"),
            }
        return None
