"""Persistent print state machine, independent of HA APIs for safety testing."""

import asyncio
import time
import uuid
from copy import deepcopy
from datetime import datetime, timedelta

from .const import DEFAULTS
from .counters import observe
from .printer_diagnostics import extract_diagnostics
from .protocol import IPPError, PrinterError, first


class BusyError(PrinterError):
    """Another operation or an unresolved print prevents submission."""


class Engine:
    def __init__(
        self, client, profile, save, notify, changed, assets, settings=None, clock=time.time
    ):
        self.client = client
        self.profile = profile
        self.save_callback = save
        self.notify_callback = notify
        self.changed = changed
        self.assets = assets
        self.config = DEFAULTS | (settings or {})
        self.clock = clock
        self.state = {}
        self.lock = asyncio.Lock()
        self.last_poll = 0
        self.last_recovery = 0
        self.online = False
        self.closing = False
        self.diagnostics_enabled = False
        self.sampled_attributes = None
        self.attributes_sampled_at = 0

    async def load(self, data):
        self.state = (
            deepcopy(data) if data else {"started_at": self.clock(), "maintenance_pages": 0}
        )
        self.state.setdefault("started_at", self.clock())
        self.state.setdefault("maintenance_pages", 0)
        self.last_poll = self.state.get(
            "last_poll_attempt_at", self.state.get("counter_observed_at", 0)
        )
        self.online = self.state.get(
            "printer_available", self.state.get("counter_status") in ("validated", "reset_rebased")
        )
        self.last_recovery = self.state.get("active", {}).get("last_recovery_at", 0)
        await self.save()

    async def save(self):
        # Never use delayed storage for a job intent or identity checkpoint.
        await self.save_callback(deepcopy(self.state))
        self.changed()

    async def status(self, value):
        self.state["status"] = value
        await self.save()

    async def notify(self, kind, message):
        await self.notify_callback(kind, message)

    def poll_interval(self):
        return self.config["poll_interval_minutes"] * 60

    def verifying(self):
        active = self.state.get("active")
        return bool(
            active
            and self.clock() - active["created_at"] < 300
            and not self.state.get("status", "").startswith("uncertain_")
        )

    def record_diagnostics(self, attrs):
        now = self.clock()
        self.sampled_attributes = attrs
        self.attributes_sampled_at = now
        self.state["printer_diagnostics"] = extract_diagnostics(
            attrs, now, self.state.get("printer_diagnostics")
        )
        self.state["diagnostics_available"] = True

    async def poll(self, force=False, refresh_diagnostics=False):
        now = self.clock()
        interval = min(self.poll_interval(), 180) if self.verifying() else self.poll_interval()
        if not force and now - self.last_poll < interval:
            return False
        self.last_poll = now
        self.state["last_poll_attempt_at"] = now
        try:
            sample = await self.client.counters(self.profile.counter_path)
            observe(self.state, sample, now, expected_interval=self.poll_interval())
            self.online = True
        except PrinterError, ValueError, OSError, TimeoutError:
            self.online = False
            self.state["counter_status"] = "unavailable_or_invalid"
        self.state["printer_available"] = self.online
        # Optional data shares this poll; it never installs a timer of its own.
        if self.diagnostics_enabled and (
            refresh_diagnostics
            or (
                not self.verifying()
                and now - self.state.get("last_diagnostics_attempt_at", 0) >= self.poll_interval()
            )
        ):
            self.state["last_diagnostics_attempt_at"] = now
            try:
                self.record_diagnostics(await self.client.attributes())
            except PrinterError, ValueError, OSError, TimeoutError:
                self.state["diagnostics_available"] = False
        await self.save()
        return True

    async def finish(self, attrs):
        active = self.state["active"]
        if first(attrs, "job-name") != active["name"]:
            await self.status("uncertain_job_identity")
            return False
        if active.get("uuid") and first(attrs, "job-uuid") != active["uuid"]:
            await self.status("uncertain_job_identity")
            return False
        state = first(attrs, "job-state")
        if state == 9:
            reasons = attrs.get("job-state-reasons", [])
            count = first(attrs, "job-impressions-completed")
            good = (
                type(count) is int
                and count >= 1
                and first(attrs, "print-color-mode") == "color"
                and not any("error" in str(x) or "abort" in str(x) for x in reasons)
            )
            if not good:
                self.state.pop("active")
                await self.status("completed_without_verified_colour_page")
                await self.failure("Printer completion did not confirm a successful colour page.")
                return True
            stamp = min(self.clock(), active["created_at"])
            self.state["last_maintenance"] = stamp
            self.state["last_color_print"] = max(self.state.get("last_color_print", 0), stamp)
            self.state["maintenance_pages"] += 1
            self.state["last_job"] = {
                "id": active["job_id"],
                "uuid": active.get("uuid"),
                "name": active["name"],
                "completed_pages": count,
            }
            self.state.pop("active")
            await self.status("completed")
            await self.poll(force=True)
            return True
        if state in (7, 8):
            self.state.pop("active")
            await self.status("cancelled_or_aborted")
            await self.failure(
                "The maintenance job was cancelled or aborted. It will not be resubmitted today."
            )
            return True
        return False

    async def failure(self, message):
        if self.config["notify_failures"]:
            await self.notify("failure", message)

    async def uncertain(self, status, message):
        await self.status(status)
        active = self.state.get("active")
        if active and not active.get("uncertain_notified"):
            active["uncertain_notified"] = True
            await self.save()
            await self.failure(message)

    async def recover(self, wait=True):
        active = self.state.get("active")
        if not active:
            return True
        if active["phase"] == "creating":
            # No document was sent until an ID checkpoint was saved.
            for job in await self.client.jobs():
                if first(job, "job-name") == active["name"]:
                    await self.client.cancel(first(job, "job-id"))
            self.state.pop("active")
            await self.status("interrupted_before_submission")
            return True
        while not self.closing:
            self.last_recovery = self.clock()
            active["last_recovery_at"] = self.last_recovery
            await self.save()
            try:
                attrs = await self.client.job(active["job_id"])
            except IPPError as exc:
                if exc.status != 0x406:
                    raise
                await self.uncertain(
                    "uncertain_history_lost",
                    "The printer lost the job history. Inspect its queue and output; automatic resubmission is blocked to avoid duplicates.",
                )
                return False
            if first(attrs, "job-name") != active["name"] or (
                active.get("uuid") and first(attrs, "job-uuid") != active["uuid"]
            ):
                await self.uncertain(
                    "uncertain_job_identity",
                    "Printer job identity changed. No unrelated job will be cancelled, and further maintenance documents are blocked pending review.",
                )
                return False  # Never cancel someone else's recycled job ID.
            if await self.finish(attrs):
                return True
            if self.clock() - active["created_at"] >= 300:
                await self.client.cancel(active["job_id"])
                attrs = await self.client.job(active["job_id"])
                if await self.finish(attrs):
                    return True
                await self.uncertain(
                    "uncertain_cancellation",
                    "The printer did not confirm cancellation. Further maintenance documents are blocked pending review.",
                )
                return False
            if not wait:
                return False
            await self.poll()
            await asyncio.sleep(3)
        return False

    async def resolve_uncertain_job(self, local_now, expected_job_name, confirmed, administrator):
        """Archive an explicitly reviewed uncertain job; never infer success or resend."""
        if self.closing or self.lock.locked():
            raise BusyError("Wait for the current printer operation")
        async with self.lock:
            active = self.state.get("active")
            if confirmed is not True or not administrator:
                raise BusyError("Explicit administrator confirmation is required")
            if (
                self.state.get("status")
                not in {
                    "uncertain_history_lost",
                    "uncertain_job_identity",
                    "uncertain_cancellation",
                }
                or not active
                or active.get("name") != expected_job_name
            ):
                raise BusyError("The uncertain job no longer matches; inspect the current status")
            attrs = await self.client.attributes()
            jobs = await self.client.jobs()
            if (
                first(attrs, "printer-state") != 3
                or first(attrs, "queued-job-count", -1) != 0
                or jobs
            ):
                raise BusyError("Printer must be reachable, idle and have an empty queue")
            previous = deepcopy(self.state)
            self.state.setdefault("manual_recoveries", []).append(
                {
                    "job": deepcopy(active),
                    "previous_status": self.state["status"],
                    "resolved_at": self.clock(),
                    "administrator": administrator,
                }
            )
            self.state.pop("active")
            self.state["status"] = "uncertain_job_cleared_manually"
            day = local_now.date().isoformat()
            for key in ("last_attempt_day", "daily_check_day"):
                self.state[key] = max(self.state.get(key, day), day)
            try:
                await self.save()
            except BaseException:
                self.state = previous
                raise

    async def print_page(self, local_now, automatic=False):
        if self.closing or self.lock.locked():
            raise BusyError("A printer operation is already running")
        async with self.lock:
            return await self._print(local_now, automatic)

    async def _print(self, local_now, automatic, counters_fresh=False):
        if self.state.get("active") and not await self.recover():
            raise BusyError("An earlier job must be reconciled before another print")
        day = local_now.date().isoformat()
        if self.state.get("last_attempt_day") == day:
            raise BusyError("Already attempted today; no duplicate page will be sent")
        if not counters_fresh:
            await self.poll(force=True)
        if automatic and (
            self.state.get("counter_status") == "reset_pending_confirmation"
            or self.state.get("counter_reset_candidate") is not None
        ):
            await self.status("waiting_for_counter_confirmation")
            return
        if automatic and not self.due():
            await self.status("recent_colour_print_detected")
            return
        self.state["last_attempt_day"] = day
        await self.save()
        if not self.online:
            await self.status("printer_unavailable")
            await self.failure(
                "Printer unavailable or counters invalid; no document was queued. Retry is at the next daily check."
            )
            return
        try:
            # Reuse a fresh attributes response from the same preflight poll.
            attrs = (
                self.sampled_attributes
                if self.sampled_attributes is not None
                and self.clock() - self.attributes_sampled_at < 5
                else await self.client.attributes()
            )
            if self.diagnostics_enabled:
                self.record_diagnostics(attrs)
                await self.save()
            if (
                first(attrs, "printer-state") != 3
                or first(attrs, "queued-job-count", -1) != 0
                or not first(attrs, "printer-is-accepting-jobs", False)
                or any(x != "none" for x in attrs.get("printer-state-reasons", []))
            ):
                await self.status("printer_not_ready")
                await self.failure(
                    "Printer busy, stopped, or reporting an error; no document was queued."
                )
                return
            active = {
                "phase": "creating",
                "name": "HA-Epson-Notes-" + uuid.uuid4().hex,
                "created_at": self.clock(),
                "page_type": self.config["page_type"],
            }
            self.state["active"] = active
            await self.save()
            job = await self.client.create(active["name"])
            job_id = first(job, "job-id")
            if type(job_id) is not int:
                raise PrinterError("Missing printer job ID")
            active.update(phase="created", job_id=job_id, uuid=first(job, "job-uuid"))
            await self.save()
            active["phase"] = "sending"
            await self.save()
            try:
                await self.client.send(job_id, self.assets[active["page_type"]])
            except PrinterError, OSError, TimeoutError:
                # A response failure is not permission to resend the document.
                pass
            active["phase"] = "sent"
            await self.save()
            await self.recover()
        except PrinterError, OSError, TimeoutError:
            await self.status("printer_network_error")
            await self.failure(
                "Printer communication failed. Existing job identity is preserved; no document is blindly resent."
            )

    def due(self):
        baseline = self.state.get("last_color_print") or self.state["started_at"]
        return self.clock() - baseline >= self.config["interval_days"] * 86400

    async def tick(self, local_now):
        if self.closing or self.lock.locked():
            return
        async with self.lock:
            polled = await self.poll()
            if self.state.get("active") and (
                self.verifying() or self.clock() - self.last_recovery >= self.poll_interval()
            ):
                await self.recover(wait=False)
            if not self.config["enabled"]:
                return
            day = local_now.date().isoformat()
            scheduled = datetime.combine(
                local_now.date(),
                datetime.strptime(self.config["print_time"], "%H:%M:%S").time(),
                tzinfo=local_now.tzinfo,
            )
            # Catch up a missed same-day check after a restart without a backlog.
            if local_now >= scheduled and self.state.get("daily_check_day") != day:
                if not polled:
                    await self.poll(force=True)
                    polled = True
                self.state["daily_check_day"] = day
                await self.save()
                if (
                    self.due()
                    and not self.state.get("active")
                    and self.state.get("last_attempt_day") != day
                ):
                    await self._print(local_now, automatic=True, counters_fresh=True)
            baseline = self.state.get("last_color_print") or self.state["started_at"]
            if (
                self.config["notify_overdue"]
                and self.clock() - baseline >= self.config["overdue_days"] * 86400
                and self.state.get("alert_day") != day
                and not polled
            ):
                await self.poll(force=True)
                baseline = self.state.get("last_color_print") or self.state["started_at"]
            if (
                self.config["notify_overdue"]
                and self.clock() - baseline >= self.config["overdue_days"] * 86400
                and self.state.get("alert_day") != day
            ):
                self.state["alert_day"] = day
                await self.save()
                await self.notify(
                    "overdue",
                    "No colour print has been observed for the configured overdue period. Check printer availability, paper, ink and the maintenance status.",
                )

    def next_print(self, local_now):
        baseline = self.state.get("last_color_print") or self.state["started_at"]
        due = datetime.fromtimestamp(
            baseline + self.config["interval_days"] * 86400, local_now.tzinfo
        )
        day = max(due.date(), local_now.date())
        value = datetime.combine(
            day,
            datetime.strptime(self.config["print_time"], "%H:%M:%S").time(),
            tzinfo=local_now.tzinfo,
        )
        if value < due or (
            value <= local_now and self.state.get("daily_check_day") == local_now.date().isoformat()
        ):
            value += timedelta(days=1)
        return value
