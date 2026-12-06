"""Bounded IPP codec. No cleaning, counter-writing or firmware operations."""

import struct


class PrinterError(Exception):
    """A printer protocol or capability error."""


class IPPError(PrinterError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"IPP error 0x{status:04x}")


def attribute(tag, name, value):
    name = name.encode("utf-8")
    if isinstance(value, str):
        value = value.encode("utf-8")
    elif isinstance(value, int):
        value = struct.pack(">i", value)
    return (
        bytes([tag]) + struct.pack(">H", len(name)) + name + struct.pack(">H", len(value)) + value
    )


def first(attrs, name, default=None):
    values = attrs.get(name)
    return values[0] if values else default


def decode(data, request_id):
    if len(data) < 9 or len(data) > 4 * 1024 * 1024:
        raise PrinterError("Invalid IPP response length")
    if struct.unpack_from(">I", data, 4)[0] != request_id:
        raise PrinterError("IPP request identity mismatch")
    status = struct.unpack_from(">H", data, 2)[0]
    groups = []
    group = {}
    name = ""
    pos = 8
    try:
        while pos < len(data):
            tag = data[pos]
            pos += 1
            if tag == 3:
                if status >= 0x400:
                    raise IPPError(status)
                return groups
            if tag < 0x10:
                group = {}
                groups.append((tag, group))
                name = ""
                continue
            n = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            if pos + n + 2 > len(data):
                raise PrinterError("Truncated IPP attribute")
            key = data[pos : pos + n].decode("utf-8", errors="replace")
            pos += n
            if key:
                name = key
            n = struct.unpack_from(">H", data, pos)[0]
            pos += 2
            if pos + n > len(data):
                raise PrinterError("Truncated IPP value")
            value = data[pos : pos + n]
            pos += n
            if tag in (0x21, 0x23) and n == 4:
                value = struct.unpack(">i", value)[0]
            elif tag == 0x22 and n == 1:
                value = bool(value[0])
            elif tag in (0x31, 0x32, 0x33):
                value = value.hex()
            else:
                value = value.decode("utf-8", errors="replace")
            group.setdefault(name, []).append(value)
    except (IndexError, struct.error) as exc:
        raise PrinterError("Malformed IPP response") from exc
    raise PrinterError("Missing IPP end marker")
