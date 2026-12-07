"""Writes the invented test files in this folder. Every file is synthetic: headers with chosen sizes and tags, no photographs.

Run it from the repository root after changing it (python3 tests/fixtures/make_fixtures.py); the files it writes are committed.
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent


def icc(desc: str, space: bytes = b"RGB ") -> bytes:
    """A minimal ICC v2 profile: a 128-byte header, a tag table with one 'desc' tag."""
    text = desc.encode("latin-1") + b"\0"
    tag = b"desc" + b"\0" * 4 + struct.pack(">I", len(text)) + text
    tag += b"\0" * (-len(tag) % 4)
    off = 128 + 4 + 12
    header = struct.pack(">I", off + len(tag)) + b"none" + b"\x02\x10\0\0" + b"mntr" + space + b"XYZ " + b"\0" * 12 + b"acsp"
    header += b"\0" * (128 - len(header))
    return header + struct.pack(">I", 1) + struct.pack(">4sII", b"desc", off, len(tag)) + tag


def seg(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def jpeg(width, height, components=3, dpi=300, profile=None) -> bytes:
    out = b"\xff\xd8" + seg(0xE0, b"JFIF\0\x01\x02\x01" + struct.pack(">HH", dpi, dpi) + b"\0\0")
    if profile:
        out += seg(0xE2, b"ICC_PROFILE\0\x01\x01" + profile)
    sof = bytes([8]) + struct.pack(">HH", height, width) + bytes([components])
    sof += b"".join(bytes([i + 1, 0x11, 0]) for i in range(components))
    out += seg(0xC0, sof)
    sos = bytes([components]) + b"".join(bytes([i + 1, 0]) for i in range(components)) + b"\0\x3f\0"
    return out + seg(0xDA, sos) + b"\0" * 16 + b"\xff\xd9"


def png(width, height, dpi=None) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    if dpi:
        ppm = round(dpi / 0.0254)
        out += chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    return out + chunk(b"IDAT", zlib.compress(b"\0" * 4)) + chunk(b"IEND", b"")


def pdf(version, pages, media_pt, trim_inset_pt, img_px, colour, per_page=1, inherit=False) -> bytes:
    """A PDF with per_page images on each page, each drawn across 1/per_page of the page's width. The image streams
    hold placeholder bytes: readers list them without decoding. inherit puts the MediaBox on the page tree only."""
    objs = []          # (number, body bytes)

    def add(body):
        objs.append(body)
        return len(objs)

    cat = add(None)
    pages_obj = add(None)
    cs = b"/DeviceRGB" if colour == "rgb" else b"/DeviceCMYK" if colour == "cmyk" else None
    if colour == "icc":
        prof = icc("sRGB IEC61966-2.1")
        icc_obj = add(b"<< /N 3 /Length %d >>\nstream\n" % len(prof) + prof + b"\nendstream")
        cs = b"[/ICCBased %d 0 R]" % icc_obj
    kids = []
    media = b"/MediaBox [0 0 %.2f %.2f]" % media_pt
    for _ in range(pages):
        data = b"\0" * 32
        ims, draw = [], b""
        w = media_pt[0] / per_page
        for k in range(per_page):
            ims.append(add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n"
                           % (img_px[0], img_px[1], cs, len(data)) + data + b"\nendstream"))
            draw += b"q %.2f 0 0 %.2f %.2f 0 cm /Im%d Do Q " % (w, media_pt[1], k * w, k)
        content = add(b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream")
        boxes = b"" if inherit else media
        if trim_inset_pt is not None:
            t = trim_inset_pt
            boxes += b" /TrimBox [%.2f %.2f %.2f %.2f]" % (t, t, media_pt[0] - t, media_pt[1] - t)
        xobjects = b" ".join(b"/Im%d %d 0 R" % (k, im) for k, im in enumerate(ims))
        kids.append(add(b"<< /Type /Page /Parent %d 0 R %s /Resources << /XObject << %s >> >> /Contents %d 0 R >>"
                        % (pages_obj, boxes, xobjects, content)))
    objs[cat - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_obj
    objs[pages_obj - 1] = b"<< /Type /Pages /Count %d /Kids [%s]%s >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids),
                                                                          b" " + media if inherit else b"")
    out = b"%%PDF-%s\n%%\xe2\xe3\xcf\xd3\n" % version.encode()
    offsets = []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, xref)


SRGB = icc("sRGB IEC61966-2.1")
FILES = {
    # PrestoPhoto 12x12 seamless: a page is 12.25 in square with bleed, 3675 px at 300 ppi; a cover side 3675 x 3750 px
    "page_12in_ok.jpg": jpeg(3675, 3675, profile=SRGB),
    "page_12in_small.jpg": jpeg(3000, 3000, profile=SRGB),
    "page_12in_cmyk.jpg": jpeg(3675, 3675, components=4, profile=icc("Invented CMYK", b"CMYK")),
    "page_12in_adobergb.jpg": jpeg(3675, 3675, profile=icc("Adobe RGB (1998)")),
    "page_12in_72dpi.png": png(3675, 3675, dpi=72),
    "cover_12in_ok.jpg": jpeg(3675, 3750, profile=SRGB),
    "truncated.jpg": jpeg(3675, 3675, profile=SRGB)[:30],
    # a 12 in lay-flat spread with 2 mm bleed: 24.157 x 12.157 in, 7248 x 3648 px at 300 ppi
    "spread_12in_ok.jpg": jpeg(7248, 3648, profile=SRGB),
    "pages_12in_ok.pdf": pdf("1.7", 4, (882.0, 882.0), 9.0, (3675, 3675), "icc"),
    "pages_12in_untagged.pdf": pdf("1.7", 4, (882.0, 882.0), 9.0, (3675, 3675), "rgb"),
    "pages_12in_bad.pdf": pdf("1.4", 2, (864.0, 864.0), None, (3000, 3000), "cmyk"),
    "pages_12in_notrim.pdf": pdf("1.7", 4, (882.0, 882.0), None, (3675, 3675), "icc"),
    "pages_12in_inherited.pdf": pdf("1.7", 4, (882.0, 882.0), None, (3675, 3675), "icc", inherit=True),
    # two pictures side by side on each page, each 6.125 in wide: 1838 px is 300 ppi placed, 150 ppi if it filled the page
    "pages_12in_placed.pdf": pdf("1.7", 4, (882.0, 882.0), 9.0, (1838, 3675), "icc", per_page=2),
    # 13 lay-flat spreads of 24 x 12 in with 2 mm bleed: 1739.34 x 875.34 pt, 7248 x 3648 px images
    "spreads_12in_ok.pdf": pdf("1.7", 13, (1739.34, 875.34), None, (7248, 3648), "icc"),
    "pages_12in_cmyk.pdf": pdf("1.7", 4, (882.0, 882.0), 9.0, (3675, 3675), "cmyk"),
    "not_a.pdf": b"%PDF-1.7\nthis file stops here\n",
    "no_header.pdf": b"plain text, not a PDF\n",
    # poppler output, invented: pdfinfo -box -f 1 -l N (page 3's TrimBox unreadable) and pdfimages -list (an smask row
    # and a stray line, both skipped)
    "pdfinfo_boxes.txt": b"""Pages:           3
Page    1 MediaBox:      0.00     0.00   882.00   882.00
Page    1 TrimBox:       9.00     9.00   873.00   873.00
Page    2 MediaBox:      0.00     0.00   882.00   882.00
Page    2 TrimBox:       9.00     9.00   873.00   873.00
Page    3 MediaBox:      0.00     0.00   882.00   882.00
Page    3 TrimBox:       not a number
""",
    "pdfimages_list.txt": b"""page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio
--------------------------------------------------------------------------------------------
   1     0 image    3675  3675  icc     3   8  jpeg   no         4  0   300   300 1200K 3.0%
   2     1 image    1838  3675  icc     3   8  jpeg   no         7  0   300   300  640K 3.2%
   2     2 smask    1838  3675  gray    1   8  image  no         8  0   300   300   10K 0.1%
this line is not an image row
""",
}

LAYOUTS = {
    # a 24 x 12 in spread layout: text 1 in from every edge and from the fold
    "layout_ok.json": {"unit": "spread", "size_in": [24, 12], "pages": [
        {"id": "s01", "kind": "interior", "blocks": [{"x": 1.0, "y": 1.0, "w": 10.0, "h": 2.0}, {"x": 13.0, "y": 9.0, "w": 10.0, "h": 2.0}]},
        {"id": "cover", "kind": "cover", "blocks": [{"x": 13.0, "y": 1.0, "w": 9.0, "h": 3.0}]},
        {"id": "s02", "kind": "interior", "blocks": []}]},
    # s01: 0.1 in from the top trim; s02: 0.1 in from the fold; cover: across the spine
    "layout_bad.json": {"unit": "spread", "size_in": [24, 12], "pages": [
        {"id": "s01", "kind": "interior", "blocks": [{"x": 1.0, "y": 0.1, "w": 10.0, "h": 2.0}]},
        {"id": "s02", "kind": "interior", "blocks": [{"x": 2.0, "y": 4.0, "w": 9.9, "h": 2.0}]},
        {"id": "cover", "kind": "cover", "blocks": [{"x": 10.0, "y": 5.0, "w": 4.0, "h": 1.0}]}]},
    "layout_invalid.json": {"unit": "triptych", "size_in": [24], "pages": [{"kind": "interior"}]},
}

if __name__ == "__main__":
    for name, data in FILES.items():
        (HERE / name).write_bytes(data)
    for name, data in LAYOUTS.items():
        (HERE / name).write_text(json.dumps(data, indent=1) + "\n")
    print(f"wrote {len(FILES) + len(LAYOUTS)} files to {HERE}")
