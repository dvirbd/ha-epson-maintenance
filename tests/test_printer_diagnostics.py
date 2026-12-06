"""Optional diagnostic parsing and reuse of the existing counter-poll cadence."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.epson_maintenance.printer_diagnostics import extract_diagnostics
from custom_components.epson_maintenance.protocol import PrinterError

from .test_engine import NOW, make


@pytest.mark.parametrize("raw,expected", [(3, "idle"), (4, "printing"), (5, "stopped"), (99, None)])
def test_global_state_and_boot_timestamp(raw, expected):
    values = extract_diagnostics({"printer-state": [raw], "printer-up-time": [3600]}, NOW)
    assert values["printer_state"] == expected
    assert values["boot_timestamp"] == NOW - 3600


@pytest.mark.parametrize("uptime", [None, -1, "unknown", True, NOW + 1])
def test_invalid_uptime_does_not_invent_boot(uptime):
    assert extract_diagnostics({"printer-up-time": [uptime]}, NOW)["boot_timestamp"] is None


def test_rounding_stability_and_actual_reboot():
    previous = {"boot_timestamp": NOW - 3600}
    assert (
        extract_diagnostics({"printer-up-time": [3600]}, NOW + 1, previous)["boot_timestamp"]
        == previous["boot_timestamp"]
    )
    assert (
        extract_diagnostics({"printer-up-time": [10]}, NOW + 1, previous)["boot_timestamp"]
        == NOW - 9
    )


async def test_default_disabled_has_no_diagnostic_request():
    engine, client, _, _ = await make()
    await engine.poll()
    assert client.counter_reads == 1 and client.attribute_reads == 0


async def test_both_diagnostics_share_one_attributes_response_per_hour():
    engine, client, _, _ = await make()
    now = [NOW]
    engine.clock = lambda: now[0]
    engine.diagnostics_enabled = True
    await engine.tick(datetime.fromtimestamp(now[0], UTC))
    assert client.counter_reads == client.attribute_reads == 1
    for _ in range(3):
        now[0] += 20
        await engine.tick(datetime.fromtimestamp(now[0], UTC))
    assert client.counter_reads == client.attribute_reads == 1
    now[0] = NOW + 3600
    await engine.tick(datetime.fromtimestamp(now[0], UTC))
    assert client.counter_reads == client.attribute_reads == 2


async def test_diagnostic_failure_preserves_successful_counter_sample():
    engine, client, _, _ = await make()
    engine.diagnostics_enabled = True
    client.attributes = AsyncMock(side_effect=PrinterError("synthetic IPP error"))
    await engine.poll()
    assert engine.online and engine.state["counters"]["color"] == 10
    assert engine.state["diagnostics_available"] is False


async def test_readiness_reuses_diagnostics_attributes_without_extra_request():
    engine, client, _, _ = await make()
    engine.diagnostics_enabled = True
    await engine.print_page(datetime.fromtimestamp(NOW, UTC))
    assert client.sent == 1 and engine.state["maintenance_pages"] == 1
    assert client.attribute_reads == 1


async def test_active_verification_does_not_add_diagnostic_polls():
    data = {
        "started_at": NOW - 10,
        "maintenance_pages": 0,
        "counters": {"color": 10, "black": 2, "total": 12},
        "counter_observed_at": NOW - 200,
        "active": {"phase": "sent", "created_at": NOW - 60, "job_id": 1, "name": "original"},
    }
    engine, client, _, _ = await make(data)
    engine.diagnostics_enabled = True
    await engine.poll()
    assert client.counter_reads == 1 and client.attribute_reads == 0
