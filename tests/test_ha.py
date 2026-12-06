"""Real HA setup, UI flows, entities, actions and reload (Linux CI)."""

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.epson_maintenance.const import DEFAULTS, DOMAIN

from .fakes import ATTRS, FakePrinter

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="HA's test fixtures require Linux fcntl"
)
if sys.platform != "win32":
    from homeassistant import config_entries
    from homeassistant.const import Platform
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

DATA = {
    "host": "printer.example",
    "pins": {"443": "00" * 32, "631": "00" * 32},
    "model": "EPSON L3250 Series",
    "identity": ATTRS["printer-uuid"][0],
    "profile": "l3250",
}


async def setup_entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="EPSON L3250 Series",
        data=DATA,
        options=DEFAULTS,
        unique_id=DATA["identity"],
    )
    entry.add_to_hass(hass)
    printer = FakePrinter()
    with patch("custom_components.epson_maintenance.Printer", return_value=printer):
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, printer


async def test_ui_flow_detects_and_requires_certificate_confirmation(hass):
    with (
        patch(
            "custom_components.epson_maintenance.config_flow.certificate_fingerprint",
            new=AsyncMock(return_value="00" * 32),
        ),
        patch(
            "custom_components.epson_maintenance.config_flow.Printer", return_value=FakePrinter()
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["step_id"] == "user"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "printer.example"}
        )
        assert result["step_id"] == "trust"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": False}
        )
        assert result["step_id"] == "trust"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"confirm": True}
        )
        assert result["step_id"] == "settings"
        with patch("custom_components.epson_maintenance.async_setup_entry", return_value=True):
            result = await hass.config_entries.flow.async_configure(result["flow_id"], DEFAULTS)
        assert result["type"] == "create_entry"
        assert result["data"]["model"] == "EPSON L3250 Series"
        assert result["options"]["enabled"] is False


async def test_invalid_host_never_probes(hass):
    with patch(
        "custom_components.epson_maintenance.config_flow.certificate_fingerprint", new=AsyncMock()
    ) as probe:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "https://user:password@printer.example/path"}
        )
        assert result["errors"] == {"host": "invalid_host"}
        probe.assert_not_called()


async def test_native_entities_and_storage_reload(hass):
    entry, printer = await setup_entry(hass)
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len(entities) == 17
    diagnostics = [
        x for x in entities if x.unique_id.endswith(("_printer_state", "_printer_boot_time"))
    ]
    assert len(diagnostics) == 2 and all(x.disabled_by is not None for x in diagnostics)
    color = next(x.entity_id for x in entities if x.unique_id.endswith("_color_pages"))
    assert hass.states.get(color).state == "10"
    button = next(x.entity_id for x in entities if x.domain == Platform.BUTTON)
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert printer.sent == 1
    assert entry.runtime_data.engine.state["maintenance_pages"] == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    with patch("custom_components.epson_maintenance.Printer", return_value=printer):
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.state["maintenance_pages"] == 1
    assert printer.sent == 1


async def test_options_flow_changes_settings_without_external_token(hass):
    entry, _ = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        DEFAULTS
        | {
            "interval_days": 10,
            "print_time": "09:30:00",
            "page_type": "minimal",
            "poll_interval_minutes": 120,
        },
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.config["interval_days"] == 10
    assert entry.runtime_data.engine.config["page_type"] == "minimal"
    assert entry.runtime_data.engine.config["poll_interval_minutes"] == 120
    assert "token" not in str(entry.data).lower()


async def test_local_number_time_select_switch(hass):
    entry, _ = await setup_entry(hass)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)

    def entity(domain):
        return next(x.entity_id for x in entities if x.domain == domain)

    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity("number"), "value": 9}, blocking=True
    )
    await hass.services.async_call(
        "time", "set_value", {"entity_id": entity("time"), "time": "08:45:00"}, blocking=True
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity("select"), "option": "minimal"},
        blocking=True,
    )
    assert entry.options["interval_days"] == 9
    assert entry.options["print_time"] == "08:45:00"
    assert entry.options["page_type"] == "minimal"


async def test_administrator_history_import_after_time_platform_load(hass):
    from homeassistant.core import Context
    from homeassistant.exceptions import HomeAssistantError

    entry, _ = await setup_entry(hass)
    context = Context(user_id="synthetic-admin")
    data = {
        "entry_id": entry.entry_id,
        "last_color_print": 1000,
        "last_maintenance": 900,
        "maintenance_pages": 2,
    }
    with patch.object(
        hass.auth, "async_get_user", new=AsyncMock(return_value=SimpleNamespace(is_admin=True))
    ):
        await hass.services.async_call(
            DOMAIN, "import_history", data, blocking=True, context=context
        )
        assert entry.runtime_data.engine.state["maintenance_pages"] == 2
        assert entry.runtime_data.engine.state["last_color_print"] == 1000
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                DOMAIN, "import_history", data, blocking=True, context=context
            )


async def test_optional_diagnostics_registry_selection_and_shared_refresh(hass):
    entry, printer = await setup_entry(hass)
    registry = er.async_get(hass)
    diagnostics = [
        x
        for x in er.async_entries_for_config_entry(registry, entry.entry_id)
        if x.unique_id.endswith(("_printer_state", "_printer_boot_time"))
    ]
    assert printer.attribute_reads == 0
    for item in diagnostics:
        registry.async_update_entity(item.entity_id, disabled_by=None)
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.diagnostics_enabled
    await entry.runtime_data.refresh()
    assert printer.attribute_reads == 1
    assert entry.runtime_data.engine.state["printer_diagnostics"]["printer_state"] == "idle"
    assert entry.runtime_data.engine.state["printer_diagnostics"]["boot_timestamp"] > 0
    for item in diagnostics:
        registry.async_update_entity(item.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert not entry.runtime_data.engine.diagnostics_enabled
    await entry.runtime_data.engine.poll(force=True)
    assert printer.attribute_reads == 1


@pytest.mark.parametrize("admin", [True, False, None])
async def test_uncertain_recovery_requires_admin_context(hass, admin):
    from homeassistant.core import Context
    from homeassistant.exceptions import HomeAssistantError

    entry, printer = await setup_entry(hass)
    engine = entry.runtime_data.engine
    engine.state.update(
        status="uncertain_history_lost",
        active={"name": "synthetic-pending", "job_id": 1, "phase": "sent", "created_at": 1},
    )
    data = {
        "entry_id": entry.entry_id,
        "expected_job_name": "synthetic-pending",
        "confirm_queue_and_output_checked": True,
    }
    with patch.object(
        hass.auth, "async_get_user", new=AsyncMock(return_value=SimpleNamespace(is_admin=admin))
    ):
        if admin:
            await hass.services.async_call(
                DOMAIN,
                "resolve_uncertain_job",
                data,
                blocking=True,
                context=Context(user_id="synthetic-admin"),
            )
            assert "active" not in engine.state
        else:
            with pytest.raises(HomeAssistantError):
                await hass.services.async_call(
                    DOMAIN,
                    "resolve_uncertain_job",
                    data,
                    blocking=True,
                    context=Context(user_id="synthetic-user") if admin is not None else Context(),
                )
            assert "active" in engine.state
    assert printer.sent == 0
