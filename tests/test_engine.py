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


async def test_default_hourly_poll_and_configurable_interval():
    engine, client, _, _ = await make()
    now = [NOW]
    engine.clock = lambda: now[0]
    assert engine.config["poll_interval_minutes"] == 60
    assert await engine.poll()
    now[0] += 3599
    assert not await engine.poll()
    assert client.counter_reads == 1
    now[0] += 1
    assert await engine.poll()
    engine.config["poll_interval_minutes"] = 5
    now[0] += 300
    assert await engine.poll()
    assert client.counter_reads == 3


async def test_reload_does_not_probe_again_within_poll_window():
    engine, client, snapshots, _ = await make()
    await engine.poll()
    restored, _, _, _ = await make(snapshots[-1], client)
    assert not await restored.poll()
    assert restored.online
    assert client.counter_reads == 1


async def test_failed_poll_does_not_retry_on_every_local_tick():
    engine, client, snapshots, _ = await make()
    client.offline = True
    await engine.tick(LOCAL)
    await engine.tick(LOCAL)
    restored, _, _, _ = await make(snapshots[-1], client)
    await restored.tick(LOCAL)
    assert client.counter_reads == 1


async def test_daily_decision_forces_fresh_sample_even_when_not_due():
    data = {
        "started_at": NOW - 86400,
        "maintenance_pages": 0,
        "counters": {"color": 9, "black": 2, "total": 11},
        "counter_observed_at": NOW - 120,
        "last_poll_attempt_at": NOW - 120,
        "last_color_print": NOW - 86400,
    }
    engine, client, _, _ = await make(data, settings={"enabled": True, "print_time": "00:00:00"})
    await engine.tick(LOCAL)
    assert client.counter_reads == 1
    assert engine.state["last_color_print"] == NOW
    assert client.sent == 0


async def test_due_decision_reuses_fresh_preflight_instead_of_double_poll():
    data = {
        "started_at": NOW - 10 * 86400,
        "maintenance_pages": 0,
        "counters": {"color": 10, "black": 2, "total": 12},
        "counter_observed_at": NOW - 120,
        "last_poll_attempt_at": NOW - 120,
        "last_color_print": NOW - 10 * 86400,
    }
    engine, client, _, _ = await make(data, settings={"enabled": True, "print_time": "00:00:00"})
    await engine.tick(LOCAL)
    assert client.sent == 1
    assert client.counter_reads == 2  # One preflight and one post-completion sample.


async def test_pending_job_keeps_frequent_counter_sampling():
    data = {
        "started_at": NOW - 10,
        "maintenance_pages": 0,
        "counters": {"color": 10, "black": 2, "total": 12},
        "counter_observed_at": NOW - 200,
        "last_poll_attempt_at": NOW - 200,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "uuid": "synthetic-job",
            "name": "original",
            "created_at": NOW - 60,
        },
    }
    engine, client, _, _ = await make(data)
    assert await engine.poll()
    assert client.counter_reads == 1


async def test_active_job_status_remains_every_three_seconds():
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
    completed = await client.job(1)
    client.job = AsyncMock(side_effect=[completed | {"job-state": [5]}, completed])
    engine, _, _, _ = await make(data, client)
    from unittest.mock import patch

    with patch(
        "custom_components.epson_maintenance.engine.asyncio.sleep", new=AsyncMock()
    ) as sleep:
        assert await engine.recover()
        sleep.assert_awaited_once_with(3)
    assert client.job.await_count == 2


async def test_old_uncertain_job_reconciliation_backs_off():
    data = {
        "started_at": NOW - 20 * 86400,
        "maintenance_pages": 0,
        "status": "uncertain_history_lost",
        "counters": {"color": 10, "black": 2, "total": 12},
        "counter_observed_at": NOW - 120,
        "last_poll_attempt_at": NOW - 120,
        "active": {
            "phase": "sent",
            "job_id": 1,
            "name": "original",
            "created_at": NOW - 400,
            "last_recovery_at": NOW - 120,
        },
    }
    engine, client, _, _ = await make(data)
    await engine.tick(LOCAL)
    assert client.counter_reads == client.job_reads == 0
