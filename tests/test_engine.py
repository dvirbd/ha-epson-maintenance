"""Crash, timeout, offline, job attribution and scheduling regression tests."""

from copy import deepcopy
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from custom_components.epson_maintenance.engine import BusyError, Engine
from custom_components.epson_maintenance.profiles import PROFILES

from .fakes import FakePrinter

NOW = 2_000_000_000
LOCAL = datetime.fromtimestamp(NOW, UTC)


async def make(data=None, client=None, settings=None):
    snapshots = []

    async def save(value):
        snapshots.append(deepcopy(value))

    client = client or FakePrinter()
    notify = AsyncMock()
    engine = Engine(
        client,
        PROFILES[0],
        save,
        notify,
        lambda: None,
        {"notes": b"notes", "minimal": b"minimal"},
        settings,
        clock=lambda: NOW,
    )
    await engine.load(data)
    return engine, client, snapshots, notify


async def test_success_and_id_checkpoint():
    engine, client, snapshots, _ = await make()

    def check():
        assert snapshots[-1]["active"]["phase"] == "sending"
        assert snapshots[-1]["active"]["job_id"] == 1

    client.saving_check = check
    await engine.print_page(LOCAL)
    assert engine.state["maintenance_pages"] == 1
    assert "active" not in engine.state
    assert client.sent == 1


async def test_restart_and_same_day_requests_never_resubmit():
    engine, client, snapshots, _ = await make()
    await engine.print_page(LOCAL)
    restored, _, _, _ = await make(snapshots[-1], client)
    with pytest.raises(BusyError):
        await restored.print_page(LOCAL)
    assert client.sent == 1


async def test_lost_send_response_only_reconciles():
    engine, client, _, _ = await make()
    client.send_timeout = True
    await engine.print_page(LOCAL)
    assert client.sent == 1
    assert engine.state["maintenance_pages"] == 1


async def test_lost_history_blocks_new_jobs_and_notifies_once():
    engine, client, _, notify = await make()
    client.lost_history = True
    await engine.print_page(LOCAL)
    assert engine.state["active"]["phase"] == "sent"
    await engine.recover(wait=False)
    assert notify.await_count == 1
    with pytest.raises(BusyError):
        await engine.print_page(LOCAL)
    assert client.sent == 1
    assert engine.state["maintenance_pages"] == 0


async def test_restart_with_pending_job_verifies_without_resend():
    data = {
        "started_at": NOW - 10,
        "maintenance_pages": 0,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "uuid": "synthetic-job",
            "name": "original",
            "created_at": NOW - 5,
        },
    }
    client = FakePrinter()
    client.name = "original"
    engine, client, _, _ = await make(data, client)
    assert await engine.recover(wait=False)
    assert client.sent == 0
    assert engine.state["maintenance_pages"] == 1


@pytest.mark.parametrize("change", [{"job-name": ["someone-else"]}, {"job-uuid": ["recycled-id"]}])
async def test_identity_mismatch_never_cancelled(change):
    data = {
        "started_at": NOW - 10,
        "maintenance_pages": 0,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "uuid": "synthetic-job",
            "name": "original",
            "created_at": NOW - 400,
        },
    }
    client = FakePrinter()
    client.name = "original"
    client.job_attrs = (await client.job(1)) | change
    engine, client, _, _ = await make(data, client)
    assert not await engine.recover(wait=False)
    assert client.cancelled == []
    assert engine.state["maintenance_pages"] == 0


@pytest.mark.parametrize(
    "change",
    [
        {"job-state": [7]},
        {"job-state": [8]},
        {"job-impressions-completed": [0]},
        {"print-color-mode": ["monochrome"]},
        {"job-state-reasons": ["job-completed-with-errors"]},
    ],
)
async def test_failure_does_not_mark_maintenance(change):
    data = {
        "started_at": NOW - 10,
        "maintenance_pages": 0,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "uuid": "synthetic-job",
            "name": "original",
            "created_at": NOW - 5,
        },
    }
    client = FakePrinter()
    client.name = "original"
    client.job_attrs = (await client.job(1)) | change
    engine, client, _, _ = await make(data, client)
    await engine.recover(wait=False)
    assert engine.state["maintenance_pages"] == 0
    assert "last_maintenance" not in engine.state


async def test_offline_never_queues_document():
    engine, client, _, notify = await make()
    client.offline = True
    await engine.print_page(LOCAL)
    assert client.created == client.sent == 0
    assert notify.await_count == 1


async def test_busy_printer_not_queued():
    engine, client, _, _ = await make()
    client.attrs["printer-state"] = [4]
    await engine.print_page(LOCAL)
    assert client.created == 0


async def test_concurrent_request_is_rejected_without_waiting():
    engine, client, _, _ = await make()
    async with engine.lock:
        with pytest.raises(BusyError):
            await engine.print_page(LOCAL)
    assert client.sent == 0


async def test_disabled_daily_check_still_tracks_counters():
    engine, client, _, _ = await make()
    await engine.tick(LOCAL)
    assert engine.state["counters"]["color"] == 10
    assert client.sent == 0


async def test_recent_external_color_stops_due_submission():
    data = {
        "started_at": NOW - 10 * 86400,
        "maintenance_pages": 0,
        "counters": {"color": 9, "black": 2, "total": 11},
        "counter_observed_at": NOW - 180,
        "last_color_print": NOW - 10 * 86400,
    }
    engine, client, _, _ = await make(data, settings={"enabled": True, "print_time": "00:00:00"})
    await engine.tick(LOCAL)
    assert engine.state["last_color_print"] == NOW
    assert client.sent == 0


async def test_overdue_notification_even_when_job_is_uncertain():
    data = {
        "started_at": NOW - 20 * 86400,
        "maintenance_pages": 0,
        "last_color_print": NOW - 20 * 86400,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "name": "original",
            "created_at": NOW - 400,
            "uncertain_notified": True,
        },
    }
    client = FakePrinter()
    client.lost_history = True
    engine, client, _, notify = await make(
        data, client, {"enabled": True, "print_time": "00:00:00"}
    )
    await engine.tick(LOCAL)
    assert any(call.args[0] == "overdue" for call in notify.await_args_list)
    assert client.sent == 0


async def test_minimal_asset_uses_same_verified_path():
    engine, client, _, _ = await make(settings={"page_type": "minimal"})
    await engine.print_page(LOCAL)
    assert engine.state["maintenance_pages"] == 1
