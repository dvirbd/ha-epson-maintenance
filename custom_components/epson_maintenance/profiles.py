"""Explicit capability profiles. Add tested model families here."""

import re
from dataclasses import dataclass

from .protocol import PrinterError, first


@dataclass(frozen=True)
class Profile:
    key: str
    model_pattern: str
    counter_path: str


PROFILES = (Profile("l3250", r"\bL3250\b", "/PRESENTATION/ADVANCED/INFO_MENTINFO/TOP"),)


def detect(attrs):
    model = first(attrs, "printer-make-and-model", "")
    profile = next((p for p in PROFILES if re.search(p.model_pattern, model, re.I)), None)
    if profile is None:
        raise PrinterError("unsupported_model")
    operations = set(attrs.get("operations-supported", []))
    if not {5, 6, 8, 9, 10, 11}.issubset(operations):
        raise PrinterError("unsupported_capabilities")
    if "image/pwg-raster" not in attrs.get("document-format-supported", []):
        raise PrinterError("unsupported_capabilities")
    if "srgb_8" not in attrs.get("pwg-raster-document-type-supported", []):
        raise PrinterError("unsupported_capabilities")
    if "000001680000016803" not in attrs.get("pwg-raster-document-resolution-supported", []):
        raise PrinterError("unsupported_capabilities")
    if "color" not in attrs.get("print-color-mode-supported", []):
        raise PrinterError("unsupported_capabilities")
    identity = first(attrs, "printer-uuid")
    if not identity:
        raise PrinterError("missing_identity")
    return profile, model, identity
