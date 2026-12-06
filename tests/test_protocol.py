"""Capability gating, input safety and malformed IPP responses."""

import struct
from copy import deepcopy

import pytest

from custom_components.epson_maintenance.client import validate_host
from custom_components.epson_maintenance.profiles import detect
from custom_components.epson_maintenance.protocol import PrinterError, attribute, decode

from .fakes import ATTRS


@pytest.mark.parametrize("host", ["192.0.2.10", "printer.example", "2001:db8::1"])
def test_host_only(host):
    assert validate_host(host) == host


@pytest.mark.parametrize(
    "host",
    [
        "https://printer.example",
        "user:secret@printer.example",
        "printer.example/path",
        "printer.example:631",
        "",
        "printer;command",
    ],
)
def test_invalid_host(host):
    with pytest.raises(ValueError):
        validate_host(host)


@pytest.mark.parametrize(
    "change",
    [
        {"printer-make-and-model": ["Other model"]},
        {"operations-supported": [11]},
        {"document-format-supported": ["application/pdf"]},
        {"pwg-raster-document-type-supported": ["sgray_8"]},
        {"printer-uuid": []},
    ],
)
def test_capabilities_fail_closed(change):
    attrs = deepcopy(ATTRS) | change
    with pytest.raises((PrinterError, IndexError)):
        detect(attrs)


def test_supported_model():
    profile, model, identity = detect(ATTRS)
    assert profile.key == "l3250"
    assert model == "EPSON L3250 Series"
    assert identity


def test_ipp_response_identity_and_truncation():
    packet = struct.pack(">BBHI", 1, 1, 0, 9) + b"\x02" + attribute(0x21, "job-id", 1) + b"\x03"
    assert decode(packet, 9)[0][1]["job-id"] == [1]
    with pytest.raises(PrinterError):
        decode(packet, 8)
    with pytest.raises(PrinterError):
        decode(packet[:-2], 9)
