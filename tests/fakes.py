"""Synthetic printer with explicit transition controls."""

from copy import deepcopy

from custom_components.epson_maintenance.protocol import IPPError

ATTRS = {
    "printer-make-and-model": ["EPSON L3250 Series"],
    "printer-uuid": ["urn:uuid:00000000-0000-4000-8000-000000000001"],
    "operations-supported": [5, 6, 8, 9, 10, 11],
    "document-format-supported": ["image/pwg-raster"],
    "pwg-raster-document-type-supported": ["srgb_8"],
    "pwg-raster-document-resolution-supported": ["000001680000016803"],
    "print-color-mode-supported": ["color", "monochrome"],
    "printer-state": [3],
    "printer-up-time": [3600],
    "queued-job-count": [0],
    "printer-is-accepting-jobs": [True],
    "printer-state-reasons": ["none"],
}


class FakePrinter:
    def __init__(self):
        self.counts = {"color": 10, "black": 2, "total": 12}
        self.attrs = deepcopy(ATTRS)
        self.sent = 0
        self.created = 0
        self.cancelled = []
        self.job_attrs = None
        self.send_timeout = False
        self.lost_history = False
        self.offline = False
        self.counter_reads = 0
        self.job_reads = 0
        self.attribute_reads = 0
        self.saving_check = None

    async def counters(self, path):
        self.counter_reads += 1
        if self.offline:
            raise OSError("synthetic offline")
        return self.counts.copy()

    async def attributes(self):
        self.attribute_reads += 1
        return self.attrs

    async def create(self, name):
        self.created += 1
        self.name = name
        return {"job-id": [1], "job-uuid": ["synthetic-job"]}

    async def send(self, job_id, data):
        if self.saving_check:
            self.saving_check()
        self.sent += 1
        self.counts["color"] += 1
        self.counts["total"] += 1
        if self.send_timeout:
            raise TimeoutError("synthetic lost response")

    async def job(self, job_id):
        self.job_reads += 1
        if self.lost_history:
            raise IPPError(0x406)
        return self.job_attrs or {
            "job-name": [self.name],
            "job-uuid": ["synthetic-job"],
            "job-state": [9],
            "print-color-mode": ["color"],
            "job-impressions-completed": [1],
            "job-state-reasons": ["completed-successfully"],
        }

    async def jobs(self):
        return []

    async def cancel(self, job_id):
        self.cancelled.append(job_id)
