"""Epson Print Maintenance: entirely local Home Assistant integration."""

import asyncio
import logging
from datetime import timedelta
from pathlib import Path
from time import time as timestamp_now

import aiohttp
import probatio as vol
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .client import Printer
from .const import DEFAULTS, DOMAIN, PLATFORMS
from .engine import Engine
from .profiles import PROFILES
from .protocol import PrinterError

_LOGGER = logging.getLogger(__name__)


class Runtime:
    def __init__(self, hass, entry, session, store, assets):
        self.hass = hass
        self.entry = entry
        self.session = session
        self.store = store
        self.signal = DOMAIN + "_" + entry.entry_id
        self.tasks = set()
        self.diagnostic_entity_ids = set()
        self.profile = next(p for p in PROFILES if p.key == entry.data["profile"])
        self.engine = Engine(
            Printer(session, entry.data["host"], entry.data["pins"]),
            self.profile,
            store.async_save,
            self.notify,
            self.changed,
            assets,
            DEFAULTS | entry.options,
        )

    @callback
    def changed(self):
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def update_diagnostic_selection(self, event=None):
        registry = er.async_get(self.hass)
        if event is not None:
            entity_id = event.data.get("entity_id")
            item = registry.async_get(entity_id) if entity_id else None
            if (item is not None and item.config_entry_id != self.entry.entry_id) or (
                item is None and entity_id not in self.diagnostic_entity_ids
            ):
                return
        suffixes = ("_printer_state", "_printer_boot_time")
        diagnostics = [
            item
            for item in er.async_entries_for_config_entry(registry, self.entry.entry_id)
            if item.unique_id.endswith(suffixes)
        ]
        self.diagnostic_entity_ids = {item.entity_id for item in diagnostics}
        self.engine.diagnostics_enabled = any(item.disabled_by is None for item in diagnostics)
        self.changed()

    async def refresh(self):
        if self.engine.lock.locked():
            raise HomeAssistantError("A printer operation is already running")
        async with self.engine.lock:
            await self.engine.poll(force=True, refresh_diagnostics=True)

    async def notify(self, kind, message):
        notification_id = DOMAIN + "_" + self.entry.entry_id + "_" + kind
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "Epson print maintenance",
                "message": message,
                "notification_id": notification_id,
            },
            blocking=True,
        )
        service = self.engine.config["notify_service"]
        if service != "persistent_only" and service.startswith("notify."):
            name = service.split(".", 1)[1]
            if self.hass.services.has_service("notify", name):
                try:
                    await self.hass.services.async_call(
                        "notify",
                        name,
                        {
                            "title": "Epson print maintenance",
                            "message": message,
                            "data": {"tag": notification_id},
                        },
                        blocking=True,
                    )
                except HomeAssistantError:
                    _LOGGER.warning("Configured mobile notification could not be delivered")

    async def configure(self, key, value):
        options = dict(self.entry.options) | {key: value}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self.engine.config = DEFAULTS | options
        self.changed()

    async def tick(self, now):
        try:
            await self.engine.tick(dt_util.now())
        except PrinterError, OSError, TimeoutError:
            _LOGGER.warning("Printer check failed; saved job state has been retained")

    async def print_page(self):
        try:
            await self.engine.print_page(dt_util.now())
        except (PrinterError, OSError, TimeoutError) as exc:
            raise HomeAssistantError(str(exc)) from exc


async def async_setup_entry(hass, entry):
    def load_assets():
        root = Path(__file__).parent
        return {key: (root / (key + ".pwg")).read_bytes() for key in ("notes", "minimal")}

    assets = await hass.async_add_executor_job(load_assets)
    store = Store(hass, 1, DOMAIN + "." + entry.entry_id)
    session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
    runtime = Runtime(hass, entry, session, store, assets)
    try:
        await runtime.engine.load(await store.async_load())
        entry.runtime_data = runtime
        hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        runtime.update_diagnostic_selection()
    except BaseException:
        await session.close()
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        raise

    async def options_updated(hass, entry):
        runtime.engine.config = DEFAULTS | entry.options
        runtime.changed()

    entry.async_on_unload(entry.add_update_listener(options_updated))
    entry.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, runtime.update_diagnostic_selection)
    )
    entry.async_on_unload(async_track_time_interval(hass, runtime.tick, timedelta(seconds=20)))
    # Track the initial task so removal cannot leave it running against a closed session.
    task = entry.async_create_background_task(hass, runtime.tick(None), "initial Epson poll")
    runtime.tasks.add(task)
    task.add_done_callback(runtime.tasks.discard)

    if not hass.services.has_service(DOMAIN, "print_page"):

        async def print_service(call):
            item = hass.data.get(DOMAIN, {}).get(call.data["entry_id"])
            if item is None:
                raise HomeAssistantError("Select a loaded Epson maintenance integration")
            await item.print_page()

        async def resolve_uncertain_job(call):
            user = (
                await hass.auth.async_get_user(call.context.user_id)
                if call.context.user_id
                else None
            )
            if user is None or not user.is_admin:
                raise HomeAssistantError("Uncertain job recovery requires an administrator")
            item = hass.data.get(DOMAIN, {}).get(call.data["entry_id"])
            if item is None:
                raise HomeAssistantError("Integration is not loaded")
            try:
                await item.engine.resolve_uncertain_job(
                    dt_util.now(),
                    call.data["expected_job_name"],
                    call.data["confirm_queue_and_output_checked"],
                    call.context.user_id,
                )
            except (PrinterError, OSError, TimeoutError) as exc:
                raise HomeAssistantError(str(exc)) from exc

        async def import_history(call):
            user = (
                await hass.auth.async_get_user(call.context.user_id)
                if call.context.user_id
                else None
            )
            if user is None or not user.is_admin:
                raise HomeAssistantError("History import requires an administrator")
            item = hass.data.get(DOMAIN, {}).get(call.data["entry_id"])
            if item is None:
                raise HomeAssistantError("Integration is not loaded")
            engine = item.engine
            if engine.lock.locked():
                raise HomeAssistantError("Wait for the current printer operation")
            async with engine.lock:
                if (
                    engine.state.get("active")
                    or engine.state.get("history_imported")
                    or engine.state["maintenance_pages"]
                ):
                    raise HomeAssistantError(
                        "History can only be imported once before a new maintenance print"
                    )
                updates = {}
                for key in ("last_color_print", "last_maintenance"):
                    if key in call.data:
                        stamp = float(call.data[key])
                        if not 0 < stamp <= timestamp_now():
                            raise HomeAssistantError("History timestamps must be in the past")
                        updates[key] = max(engine.state.get(key, 0), stamp)
                engine.state.update(updates)
                engine.state["maintenance_pages"] = call.data.get("maintenance_pages", 0)
                engine.state["history_imported"] = True
                await engine.save()

        hass.services.async_register(
            DOMAIN, "print_page", print_service, schema=vol.Schema({vol.Required("entry_id"): str})
        )
        hass.services.async_register(
            DOMAIN,
            "resolve_uncertain_job",
            resolve_uncertain_job,
            schema=vol.Schema(
                {
                    vol.Required("entry_id"): str,
                    vol.Required("expected_job_name"): str,
                    vol.Required("confirm_queue_and_output_checked"): bool,
                }
            ),
        )
        hass.services.async_register(
            DOMAIN,
            "import_history",
            import_history,
            schema=vol.Schema(
                {
                    vol.Required("entry_id"): str,
                    vol.Optional("last_color_print"): vol.Coerce(float),
                    vol.Optional("last_maintenance"): vol.Coerce(float),
                    vol.Optional("maintenance_pages", default=0): vol.All(
                        vol.Coerce(int), vol.Range(min=0)
                    ),
                }
            ),
        )
    return True


async def async_unload_entry(hass, entry):
    runtime = entry.runtime_data
    runtime.engine.closing = True
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        runtime.engine.closing = False
        return False
    # Timer callbacks are cancelled by config-entry unload callbacks. Active
    # document intent is already saved; cancellation must never trigger a resend.
    for task in tuple(runtime.tasks):
        task.cancel()
    if runtime.tasks:
        await asyncio.gather(*runtime.tasks, return_exceptions=True)
    async with runtime.engine.lock:
        await runtime.engine.save()
    await runtime.session.close()
    hass.data[DOMAIN].pop(entry.entry_id, None)
    if not hass.data[DOMAIN]:
        hass.services.async_remove(DOMAIN, "print_page")
        hass.services.async_remove(DOMAIN, "import_history")
        hass.services.async_remove(DOMAIN, "resolve_uncertain_job")
    return True
