"""Asynchronous, certificate-pinned Epson IPPS and read-only counter client."""

import asyncio
import hashlib
import ipaddress
import re
import ssl
import struct
from functools import wraps

import aiohttp

from .counters import parse_counters
from .protocol import PrinterError, attribute, decode


async def limited_body(response, limit):
    chunks = []
    size = 0
    async for chunk in response.content.iter_chunked(65536):
        size += len(chunk)
        if size > limit:
            raise PrinterError("Printer response too large")
        chunks.append(chunk)
    return b"".join(chunks)


def network_errors(method):
    @wraps(method)
    async def guarded(*args, **kwargs):
        try:
            return await method(*args, **kwargs)
        except aiohttp.ClientError as exc:
            raise PrinterError("Printer network or certificate verification failed") from exc

    return guarded


def required_group(groups, tag):
    """Require one nonempty expected group instead of leaking KeyError."""
    matches = [attrs for group, attrs in groups if group == tag]
    if len(matches) != 1 or not isinstance(matches[0], dict) or not matches[0]:
        raise PrinterError("Missing or invalid expected IPP attribute group")
    return matches[0]


def validate_host(value):
    value = value.strip().strip("[]")
    try:
        ipaddress.ip_address(value)
    except ValueError:
        if not re.fullmatch(r"(?=.{1,253}$)[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?", value):
            raise ValueError("Enter only an IP address or hostname") from None
    return value


async def certificate_fingerprint(host, port):
    """Inspect a certificate for explicit TOFU confirmation; send no HTTP data."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    async with asyncio.timeout(10):
        _, writer = await asyncio.open_connection(host, port, ssl=context, server_hostname=host)
        try:
            cert = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
            return hashlib.sha256(cert).hexdigest()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError, ssl.SSLError:
                pass


class Printer:
    def __init__(self, session, host, pins):
        self.session = session
        self.host = validate_host(host)
        bracketed = f"[{self.host}]" if ":" in self.host else self.host
        self.uri = f"ipp://{bracketed}:631/ipp/print"
        self.ipp_url = f"https://{bracketed}:631/ipp/print"
        self.web_url = f"https://{bracketed}"
        self.pins = {
            int(port): aiohttp.Fingerprint(bytes.fromhex(pin)) for port, pin in pins.items()
        }
        self.request_id = 0

    @network_errors
    async def call(self, op, operation=b"", job=b"", document=b""):
        self.request_id += 1
        rid = self.request_id
        body = struct.pack(">BBHI", 1, 1, op, rid) + b"\x01"
        body += attribute(0x47, "attributes-charset", "utf-8")
        body += attribute(0x48, "attributes-natural-language", "en")
        body += attribute(0x45, "printer-uri", self.uri) + operation
        if job:
            body += b"\x02" + job
        body += b"\x03" + document
        async with self.session.post(
            self.ipp_url,
            data=body,
            headers={"Content-Type": "application/ipp"},
            ssl=self.pins[631],
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=40, connect=5),
        ) as response:
            if response.status != 200:
                raise PrinterError("IPP HTTP request failed")
            data = await limited_body(response, 4 * 1024 * 1024)
        return decode(data, rid)

    async def attributes(self):
        return required_group(await self.call(11), 4)

    @network_errors
    async def counters(self, path):
        async with self.session.get(
            self.web_url + path,
            headers={"Cookie": "EPSON_COOKIE_LANG=lang_b&1/lang_a&1"},
            ssl=self.pins[443],
            allow_redirects=False,
            timeout=aiohttp.ClientTimeout(total=20, connect=5),
        ) as response:
            if response.status != 200:
                raise PrinterError("Counter HTTP request failed")
            data = await limited_body(response, 1024 * 1024)
        return parse_counters(data.decode("utf-8", errors="replace"))

    async def create(self, name):
        operation = (
            attribute(0x42, "requesting-user-name", "home-assistant")
            + attribute(0x42, "job-name", name)
            + attribute(0x22, "ipp-attribute-fidelity", b"\x01")
        )
        job = (
            attribute(0x21, "copies", 1)
            + attribute(0x44, "media", "iso_a4_210x297mm")
            + attribute(0x44, "sides", "one-sided")
            + attribute(0x44, "print-color-mode", "color")
            + attribute(0x23, "print-quality", 4)
        )
        return required_group(await self.call(5, operation, job), 2)

    async def send(self, job_id, document):
        operation = (
            attribute(0x21, "job-id", job_id)
            + attribute(0x42, "requesting-user-name", "home-assistant")
            + attribute(0x49, "document-format", "image/pwg-raster")
            + attribute(0x22, "last-document", b"\x01")
        )
        return await self.call(6, operation, document=document)

    async def job(self, job_id):
        return required_group(await self.call(9, attribute(0x21, "job-id", job_id)), 2)

    async def cancel(self, job_id):
        return await self.call(
            8,
            attribute(0x21, "job-id", job_id)
            + attribute(0x42, "requesting-user-name", "home-assistant"),
        )

    async def jobs(self):
        return [
            attrs
            for tag, attrs in await self.call(
                10,
                attribute(0x44, "which-jobs", "not-completed")
                + attribute(0x22, "my-jobs", b"\x00"),
            )
            if tag == 2
        ]
