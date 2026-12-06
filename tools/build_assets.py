"""Rebuild bundled A4 PDFs and 360 dpi sRGB PWG Raster (ReportLab/Pillow/Poppler)."""

import struct
import subprocess
import tempfile
from pathlib import Path

from PIL import Image
from reportlab.lib.colors import CMYKColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

ROOT = Path(__file__).resolve().parents[1] / "custom_components/epson_maintenance"
COLORS = [
    CMYKColor(1, 0, 0, 0),
    CMYKColor(0, 1, 0, 0),
    CMYKColor(0, 0, 1, 0),
    CMYKColor(0, 0, 0, 1),
]


def pdf(kind):
    target = ROOT / (kind + ".pdf")
    canvas = Canvas(str(target), pagesize=A4, invariant=1)
    canvas.setTitle("Notes" if kind == "notes" else "Minimal maintenance")
    canvas.setAuthor("Epson Print Maintenance contributors")
    width, height = A4
    if kind == "minimal":
        for i, color in enumerate(COLORS):
            canvas.setFillColor(color)
            canvas.rect((13 + i * 9) * mm, height - 20 * mm, 8 * mm, 1.5 * mm, fill=1, stroke=0)
    else:
        for bottom in (height / 2, 0):
            top = bottom + height / 2
            canvas.setFillColor(CMYKColor(0, 0, 0, 0.85))
            canvas.setFont("Helvetica", 19)
            canvas.drawString(13 * mm, top - 18 * mm, "NOTES")
            canvas.setFont("Helvetica", 10)
            canvas.drawRightString(width - 18 * mm, top - 18 * mm, "Date: __________")
            segment = (width - 26 * mm) / 4
            for i, color in enumerate(COLORS):
                canvas.setFillColor(color)
                canvas.rect(
                    13 * mm + i * segment, top - 24 * mm, segment, 1.5 * mm, fill=1, stroke=0
                )
            canvas.setStrokeColor(CMYKColor(0, 0, 0, 0.2))
            canvas.setLineWidth(0.3)
            for line in range(13):
                y = top - (33 + line * 8.3) * mm
                canvas.line(13 * mm, y, width - 13 * mm, y)
        canvas.setStrokeColor(CMYKColor(0, 0, 0, 0.25))
        canvas.setDash(2, 4)
        canvas.line(8 * mm, height / 2, width - 8 * mm, height / 2)
    canvas.showPage()
    canvas.save()
    return target


def row_rle(row):
    result = bytearray()
    i = 0
    while i < len(row):
        pixel = row[i : i + 3]
        run = 1
        while (
            run < 128 and i + run * 3 < len(row) and row[i + run * 3 : i + (run + 1) * 3] == pixel
        ):
            run += 1
        result.append(run - 1)
        result.extend(pixel)
        i += run * 3
    return result


def pwg(image):
    header = bytearray(1796)
    header[:64] = b"PwgRaster".ljust(64, b"\0")
    header[128:192] = b"stationery".ljust(64, b"\0")

    def integer(offset, value):
        struct.pack_into(">I", header, offset, value)

    for offset, value in [
        (276, 360),
        (280, 360),
        (340, 1),
        (352, 595),
        (356, 842),
        (372, image.width),
        (376, image.height),
        (384, 8),
        (388, 24),
        (392, image.width * 3),
        (400, 19),
        (420, 3),
    ]:
        integer(offset, value)
    struct.pack_into(">f", header, 424, 1.0)
    struct.pack_into(">ff", header, 428, 210 / 25.4 * 72, 297 / 25.4 * 72)
    for index, value in [(0, 1), (1, 1), (2, 1), (5, image.width), (6, image.height), (8, 4)]:
        integer(452 + index * 4, value)
    header[1732:1796] = b"iso_a4_210x297mm".ljust(64, b"\0")
    payload = bytearray(b"RaS2" + header)
    data = image.tobytes()
    stride = image.width * 3
    row = 0
    while row < image.height:
        scan = data[row * stride : (row + 1) * stride]
        repeat = 1
        while (
            repeat < 256
            and row + repeat < image.height
            and data[(row + repeat) * stride : (row + repeat + 1) * stride] == scan
        ):
            repeat += 1
        payload.append(repeat - 1)
        payload.extend(row_rle(scan))
        row += repeat
    return payload


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        for kind in ("notes", "minimal"):
            source = pdf(kind)
            stem = Path(directory) / kind
            subprocess.run(
                ["pdftoppm", "-r", "360", "-singlefile", str(source), str(stem)], check=True
            )
            with Image.open(str(stem) + ".ppm") as image:
                (ROOT / (kind + ".pwg")).write_bytes(pwg(image.convert("RGB")))
