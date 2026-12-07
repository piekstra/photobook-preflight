"""Image headers read with the standard library: pixel size, bit depth, colour mode, density tag and embedded ICC profile.

JPEG and PNG are parsed directly. Other formats need Pillow, imported only when such a file is read.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path


def icc_description(icc: bytes) -> str:
    try:
        n = struct.unpack(">I", icc[128:132])[0]
        for i in range(n):
            sig, off, size = struct.unpack(">4sII", icc[132 + 12 * i:144 + 12 * i])
            if sig != b"desc":
                continue
            t = icc[off:off + size]
            if t[:4] == b"desc":
                ln = struct.unpack(">I", t[8:12])[0]
                return t[12:12 + ln].rstrip(b"\0").decode("latin-1")
            if t[:4] == b"mluc":
                rlen, roff = struct.unpack(">II", t[20:28])
                return t[roff:roff + rlen].decode("utf-16-be", "replace")
    except (struct.error, IndexError):
        pass
    return "(unreadable description)"


def jpeg_info(path: Path) -> dict:
    info = {"format": "jpeg", "icc": None, "dpi": None, "adobe_transform": None}
    icc = {}
    with open(path, "rb") as f:
        if f.read(2) != b"\xff\xd8":
            raise ValueError("not a JPEG")
        while True:
            b = f.read(1)
            if not b:
                break
            if b != b"\xff":
                continue
            m = f.read(1)
            while m == b"\xff":
                m = f.read(1)
            mk = m[0]
            if mk in (0xD8, 0x01) or 0xD0 <= mk <= 0xD7:
                continue
            ln = struct.unpack(">H", f.read(2))[0]
            seg = f.read(ln - 2)
            if mk == 0xE0 and seg[:5] == b"JFIF\0":
                units, xd, yd = seg[7], *struct.unpack(">HH", seg[8:12])
                info["dpi"] = (xd, yd) if units == 1 else (round(xd * 2.54), round(yd * 2.54)) if units == 2 else None
            elif mk == 0xE2 and seg[:12] == b"ICC_PROFILE\0":
                icc[seg[12]] = seg[14:]
            elif mk == 0xEE and seg[:5] == b"Adobe":
                info["adobe_transform"] = seg[11] if len(seg) > 11 else None
            elif 0xC0 <= mk <= 0xCF and mk not in (0xC4, 0xC8, 0xCC):
                info["bits"], info["height"], info["width"], info["components"] = seg[0], *struct.unpack(">HH", seg[1:5]), seg[5]
            elif mk == 0xDA:
                break
    if "width" not in info:
        raise ValueError("no frame header: truncated or not a JPEG image")
    if icc:
        data = b"".join(icc[k] for k in sorted(icc))
        info["icc"] = {"bytes": len(data), "space": data[16:20].decode("latin-1").strip(), "desc": icc_description(data)}
    info["mode"] = {1: "gray", 3: "rgb", 4: "cmyk"}.get(info.get("components"), "unknown")
    return info


def png_info(path: Path) -> dict:
    info = {"format": "png", "icc": None, "dpi": None}
    with open(path, "rb") as f:
        if f.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("not a PNG")
        while True:
            h = f.read(8)
            if len(h) < 8:
                break
            ln, typ = struct.unpack(">I4s", h)
            if typ == b"IDAT":
                break
            d = f.read(ln); f.read(4)
            if typ == b"IHDR":
                info["width"], info["height"], info["bits"], ct = struct.unpack(">IIBB", d[:10])
                info["mode"] = {0: "gray", 2: "rgb", 3: "palette", 4: "gray", 6: "rgb"}.get(ct, "unknown")
            elif typ == b"pHYs":
                x, y, unit = struct.unpack(">IIB", d)
                info["dpi"] = (round(x * 0.0254), round(y * 0.0254)) if unit == 1 else None
            elif typ == b"iCCP":
                name, rest = d.split(b"\0", 1)
                data = zlib.decompress(rest[1:])
                info["icc"] = {"bytes": len(data), "space": data[16:20].decode("latin-1").strip(), "desc": icc_description(data)}
            elif typ == b"sRGB":
                info["icc"] = {"bytes": 0, "space": "RGB", "desc": "sRGB chunk"}
    if "width" not in info:
        raise ValueError("no IHDR chunk: truncated or not a PNG image")
    return info


def image_info(path: Path) -> dict:
    """Header facts of a JPEG, PNG or (with Pillow) other image. ValueError when the file is not a readable image."""
    try:
        return _image_info(Path(path))
    except (struct.error, IndexError, zlib.error) as e:
        raise ValueError(f"truncated or malformed header ({e})")


def _image_info(path: Path) -> dict:
    with open(path, "rb") as f:
        head = f.read(8)
    if head[:2] == b"\xff\xd8":
        return jpeg_info(path)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return png_info(path)
    try:
        from PIL import Image
    except ImportError:
        raise ValueError("not JPEG or PNG, and Pillow is not available to read it")
    with Image.open(path) as im:
        icc = im.info.get("icc_profile")
        return {"format": (im.format or "").lower(), "width": im.width, "height": im.height, "bits": 8,
                "mode": {"RGB": "rgb", "CMYK": "cmyk", "L": "gray"}.get(im.mode, im.mode.lower()),
                "dpi": tuple(round(x) for x in im.info["dpi"]) if "dpi" in im.info else None,
                "icc": {"bytes": len(icc), "space": icc[16:20].decode("latin-1").strip(), "desc": icc_description(icc)} if icc else None}
