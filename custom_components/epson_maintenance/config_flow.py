"""UI-only setup, certificate confirmation, options and address reconfiguration."""

import asyncio
from datetime import time

import aiohttp
import probatio as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .client import Printer, certificate_fingerprint, validate_host
from .const import DEFAULTS, DOMAIN
from .profiles import detect
from .protocol import PrinterError


def settings_schema(hass, values):
    services = ["persistent_only"] + [
        "notify." + name
        for name in hass.services.async_services().get("notify", {})
        if name not in ("send_message", "persistent_notification")
    ]
    if values["notify_service"] not in services:
        services.append(values["notify_service"])
    return vol.Schema(
        {
            vol.Required("enabled", default=values["enabled"]): selector.BooleanSelector(),
            vol.Required("interval_days", default=values["interval_days"]): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=90, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required("print_time", default=values["print_time"]): selector.TimeSelector(),
            vol.Required(
                "poll_interval_minutes", default=values["poll_interval_minutes"]
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=1440, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required("page_type", default=values["page_type"]): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["notes", "minimal"], translation_key="page_type"
                )
            ),
            vol.Required(
                "notify_failures", default=values["notify_failures"]
            ): selector.BooleanSelector(),
            vol.Required(
                "notify_overdue", default=values["notify_overdue"]
            ): selector.BooleanSelector(),
            vol.Required("overdue_days", default=values["overdue_days"]): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=365, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                "notify_service", default=values["notify_service"]
            ): selector.SelectSelector(selector.SelectSelectorConfig(options=services)),
        }
    )


def normalized(values):
    return values | {
        "interval_days": int(values["interval_days"]),
        "poll_interval_minutes": int(values["poll_interval_minutes"]),
        "overdue_days": int(values["overdue_days"]),
        "print_time": time.fromisoformat(values["print_time"]).isoformat(),
    }


class EpsonFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return EpsonOptionsFlow()

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input:
            try:
                host = validate_host(user_input["host"])
                pins = dict(
                    zip(
                        ("443", "631"),
                        await asyncio.gather(
                            certificate_fingerprint(host, 443), certificate_fingerprint(host, 631)
                        ),
                        strict=True,
                    )
                )
                async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
                    client = Printer(session, host, pins)
                    attrs = await client.attributes()
                    profile, model, identity = detect(attrs)
                    await client.counters(profile.counter_path)
                await self.async_set_unique_id(identity)
                if self.context.get("source") != "reconfigure":
                    self._abort_if_unique_id_configured()
                elif identity != self._get_reconfigure_entry().unique_id:
                    return self.async_abort(reason="wrong_printer")
                self._pending = {
                    "host": host,
                    "pins": pins,
                    "model": model,
                    "identity": identity,
                    "profile": profile.key,
                }
                return await self.async_step_trust()
            except ValueError:
                errors["host"] = "invalid_host"
            except PrinterError as exc:
                key = str(exc)
                errors["base"] = (
                    key
                    if key in ("unsupported_model", "unsupported_capabilities", "missing_identity")
                    else "cannot_connect"
                )
            except aiohttp.ClientError, OSError, TimeoutError:
                errors["base"] = "cannot_connect"
        default = (
            self._get_reconfigure_entry().data["host"]
            if self.context.get("source") == "reconfigure"
            else ""
        )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required("host", default=default): selector.TextSelector()}
            ),
            errors=errors,
        )

    async def async_step_trust(self, user_input=None):
        if user_input and user_input.get("confirm"):
            if self.context.get("source") == "reconfigure":
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates=self._pending
                )
            return await self.async_step_settings()
        return self.async_show_form(
            step_id="trust",
            data_schema=vol.Schema(
                {vol.Required("confirm", default=False): selector.BooleanSelector()}
            ),
            description_placeholders={
                "model": self._pending["model"],
                "host": self._pending["host"],
                "web_fingerprint": self._pending["pins"]["443"],
                "ipp_fingerprint": self._pending["pins"]["631"],
            },
        )

    async def async_step_settings(self, user_input=None):
        if user_input:
            return self.async_create_entry(
                title=self._pending["model"], data=self._pending, options=normalized(user_input)
            )
        return self.async_show_form(
            step_id="settings", data_schema=settings_schema(self.hass, DEFAULTS)
        )

    async def async_step_reconfigure(self, user_input=None):
        return await self.async_step_user(user_input)


class EpsonOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input:
            return self.async_create_entry(title="", data=normalized(user_input))
        return self.async_show_form(
            step_id="init",
            data_schema=settings_schema(self.hass, DEFAULTS | self.config_entry.options),
        )
