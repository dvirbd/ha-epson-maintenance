"""Synthetic regressions for uncertain recovery, malformed IPP and counter resets."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from custom_components.epson_maintenance.client import Printer
from custom_components.epson_maintenance.engine import BusyError
from custom_components.epson_maintenance.protocol import PrinterError

from .test_engine import LOCAL, NOW, make


@pytest.mark.parametrize(
    "method,args,tag", [("attributes", (), 4), ("create", ("synthetic",), 2), ("job", (1,), 2)]
)
@pytest.mark.parametrize("kind", ["missing", "empty", "duplicate"])
async def test_expected_ipp_group_is_validated(method, args, tag, kind):
    printer = Printer(None, "printer.example", {"443": "00" * 32, "631": "00" * 32})
    attrs = {"synthetic": [1]}
    groups = {
        "missing": [(1, attrs)],
        "empty": [(tag, {})],
        "duplicate": [(tag, attrs), (tag, attrs)],
    }[kind]
    printer.call = AsyncMock(return_value=groups)
    with pytest.raises(PrinterError):
        await getattr(printer, method)(*args)


async def test_get_jobs_empty_queue_is_valid():
    printer = Printer(None, "printer.example", {"443": "00" * 32, "631": "00" * 32})
    printer.call = AsyncMock(return_value=[(1, {"status-message": ["ok"]})])
    assert await printer.jobs() == []


def uncertain(status="uncertain_history_lost"):
    return {
        "started_at": NOW - 864000,
        "last_color_print": NOW - 864000,
        "last_maintenance": NOW - 900000,
        "maintenance_pages": 3,
        "last_job": {"id": 2},
        "status": status,
        "active": {
            "name": "synthetic-pending",
            "job_id": 1,
            "phase": "sent",
            "created_at": NOW - 86400,
        },
    }


@pytest.mark.parametrize(
    "status", ["uncertain_history_lost", "uncertain_job_identity", "uncertain_cancellation"]
)
async def test_recovery_archives_without_success_or_same_day_retry(status):
    before = uncertain(status)
    engine, client, snapshots, _ = await make(before)
    await engine.resolve_uncertain_job(LOCAL, "synthetic-pending", True, "synthetic-admin")
    assert "active" not in engine.state
    assert engine.state["manual_recoveries"][0]["job"] == before["active"]
    assert engine.state["manual_recoveries"][0]["previous_status"] == status
    for key in ("last_color_print", "last_maintenance", "maintenance_pages", "last_job"):
        assert engine.state[key] == before[key]
    restored, _, _, _ = await make(snapshots[-1])
    with pytest.raises(BusyError):
        await restored.print_page(LOCAL)
    assert client.sent == 0 and not client.cancelled


@pytest.mark.parametrize("change", ["confirmation", "identity", "status", "busy", "offline"])
async def test_recovery_refuses_unsafe_requests(change):
    engine, client, _, _ = await make(uncertain())
    name = "synthetic-pending"
    confirm = True
    if change == "confirmation":
        confirm = False
    if change == "identity":
        name = "stale-job"
    if change == "status":
        engine.state["status"] = "printer_network_error"
    if change == "busy":
        client.jobs = AsyncMock(return_value=[{"job-id": [99]}])
    if change == "offline":
        client.attributes = AsyncMock(side_effect=OSError("offline"))
    before = deepcopy(engine.state)
    with pytest.raises((PrinterError, OSError)):
        await engine.resolve_uncertain_job(LOCAL, name, confirm, "synthetic-admin")
    assert engine.state == before and client.sent == 0 and not client.cancelled


async def test_recovery_storage_failure_preserves_pending():
    engine, _, _, _ = await make(uncertain())
    before = deepcopy(engine.state)
    engine.save_callback = AsyncMock(side_effect=OSError("storage unavailable"))
    with pytest.raises(OSError):
        await engine.resolve_uncertain_job(LOCAL, "synthetic-pending", True, "synthetic-admin")
    assert engine.state == before


async def test_reset_blocks_automatic_until_confirmed_and_survives_restart():
    state = {
        "started_at": NOW - 864000,
        "last_color_print": NOW - 864000,
        "counters": {"color": 10, "black": 2, "total": 12},
        "counter_observed_at": NOW - 120,
    }
    engine, client, snapshots, _ = await make(
        state, settings={"enabled": True, "print_time": "00:00:00"}
    )
    client.counts = {"color": 0, "black": 0, "total": 0}
    await engine.tick(LOCAL)
    assert engine.state["counter_status"] == "reset_pending_confirmation"
    assert engine.state["status"] == "waiting_for_counter_confirmation" and client.sent == 0
    restored, client, _, _ = await make(snapshots[-1])
    client.counts = {"color": 0, "black": 0, "total": 0}
    await restored.print_page(LOCAL, automatic=True)
    assert restored.state["counter_status"] == "validated"
    assert client.sent == 1


async def test_pending_reset_candidate_survives_failed_read_and_blocks_submission():
    engine, client, _, _ = await make(
        {
            "started_at": NOW - 864000,
            "last_color_print": NOW - 864000,
            "counter_reset_candidate": {"color": 0, "black": 0, "total": 0},
            "counter_status": "unavailable_or_invalid",
        }
    )
    client.counters = AsyncMock(side_effect=OSError("offline"))
    await engine.print_page(LOCAL, automatic=True)
    assert client.sent == 0 and "active" not in engine.state
    assert engine.state["status"] == "waiting_for_counter_confirmation"


async def test_recovery_refuses_concurrent_operation():
    engine, client, _, _ = await make(uncertain())
    async with engine.lock:
        with pytest.raises(BusyError):
            await engine.resolve_uncertain_job(LOCAL, "synthetic-pending", True, "synthetic-admin")
    assert "active" in engine.state and client.sent == 0
