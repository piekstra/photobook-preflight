"""PDF page boxes and embedded images: poppler's pdfinfo and pdfimages when installed, a byte scan of the file otherwise."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path


class BadPDF(Exception):
    """poppler could not read the file: reported as a failed check, not a crash"""


class MissingTool(Exception):
    """the reader asked for is not installed: the check cannot run"""


def poppler(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise BadPDF(f"{cmd[0]} exit {r.returncode}: {(r.stderr or r.stdout).strip()[:200]}")
    return r.stdout


def parse_pdfinfo_boxes(txt: str) -> list:
    """`pdfinfo -box -f 1 -l N` output -> [{MediaBox: [x0, y0, x1, y1], TrimBox: ..., BleedBox: ...}] in page order"""
    pages = {}
    for line in txt.splitlines():
        mm = re.match(r"Page\s+(\d+)\s+(MediaBox|TrimBox|BleedBox):\s+(.*)", line)
        if mm:
            try:
                pages.setdefault(int(mm.group(1)), {})[mm.group(2)] = [float(x) for x in mm.group(3).split()]
            except ValueError:
                continue
    return [pages[k] for k in sorted(pages)]


def parse_pdfimages_list(txt: str) -> list:
    """`pdfimages -list` output -> one dict per image row; header, rule and malformed rows are skipped"""
    out = []
    for line in txt.splitlines()[2:]:
        p = line.split()
        if len(p) >= 14 and p[2] == "image" and all(x.isdigit() for x in (p[0], p[3], p[4], p[6], p[7], p[12], p[13])):
            out.append({"page": int(p[0]), "width": int(p[3]), "height": int(p[4]), "colour": p[5],
                        "components": int(p[6]), "bits": int(p[7]), "encoding": p[8], "ppi": (int(p[12]), int(p[13]))})
    return out


def _floats(raw: bytes):
    try:
        return [float(x) for x in raw.split()]
    except ValueError:      # an indirect reference ("12 0 R") or junk: not a literal box
        return None


def _declared(page: dict) -> dict:
    """a page's boxes, with a TrimBox or BleedBox equal to the MediaBox dropped: poppler prints one even when the file
    declares none, and a box equal to the page says nothing about trim or bleed"""
    mb = page.get("MediaBox")
    return {k: b for k, b in page.items() if k == "MediaBox" or mb is None or any(abs(x - y) > 0.01 for x, y in zip(b, mb))}


PAGE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


def pdf_info(path: Path, backend: str = "auto") -> dict:
    """Version, size, page boxes and embedded images. backend: "auto" (poppler when installed), "poppler" or "scan".

    Images carry "ppi" at their placed size (poppler) or, from the scan, assuming each image fills its page
    ("ppi_assumed": True). BadPDF when the file is not a PDF the backend can read."""
    path = Path(path)
    if backend not in ("auto", "poppler", "scan"):
        raise ValueError(f"unknown PDF backend {backend!r}")
    with open(path, "rb") as f:
        head = f.read(1024)
    m = re.search(rb"%PDF-(\d\.\d)", head)
    if not m:
        raise BadPDF(f"{path.name}: no %PDF header")
    out = {"version": m.group(1).decode(), "bytes": path.stat().st_size, "pages": [], "images": []}
    have = shutil.which("pdfinfo") and shutil.which("pdfimages")
    if backend == "poppler" and not have:
        raise MissingTool("poppler (pdfinfo, pdfimages) is not installed; install it or use the scan backend")
    if backend != "scan" and have:
        out["backend"] = "poppler pdfinfo/pdfimages"
        out["pages"] = [_declared(p) for p in parse_pdfinfo_boxes(poppler(["pdfinfo", "-box", "-f", "1", "-l", "100000", str(path)]))]
        out["images"] = parse_pdfimages_list(poppler(["pdfimages", "-list", str(path)]))
    else:
        out["backend"] = "stdlib byte scan (one image per page assumed)"
        out["pages"], out["images"] = _scan(path)
    if not out["pages"]:
        raise BadPDF(f"{path.name}: no pages found")
    return out


def _scan(path: Path):
    boxes, imgs, seen, n_pages = {"MediaBox": [], "TrimBox": []}, [], set(), 0
    with open(path, "rb") as f:
        pos, tail = 0, b""
        while True:
            chunk = f.read(16 << 20)
            if not chunk:
                break
            buf, base = tail + chunk, pos - len(tail)
            for mm in PAGE.finditer(buf):
                if ("page", base + mm.start()) not in seen:
                    seen.add(("page", base + mm.start()))
                    n_pages += 1
            for key in boxes:
                for mm in re.finditer(rb"/" + key.encode() + rb"\s*\[([^\]]*)\]", buf):
                    if (key, base + mm.start()) not in seen:
                        seen.add((key, base + mm.start()))
                        box = _floats(mm.group(1))
                        if box and len(box) == 4:
                            boxes[key].append(box)
            for mm in re.finditer(rb"/Subtype\s*/Image", buf):
                at = base + mm.start()
                if at in seen:
                    continue
                seen.add(at)
                win = buf[max(0, mm.start() - 400):mm.end() + 400]
                g = lambda rx: (re.search(rx, win) or [None, None])[1]
                w, h, cs, bpc = g(rb"/Width\s+(\d+)"), g(rb"/Height\s+(\d+)"), g(rb"/ColorSpace\s*(/\w+|\[[^\]]*\])"), g(rb"/BitsPerComponent\s+(\d+)")
                cs = (cs or b"?").decode("latin-1")
                imgs.append({"page": len(imgs) + 1, "width": int(w or 0), "height": int(h or 0),
                             "colour": "icc" if "ICCBased" in cs else {"/DeviceRGB": "rgb", "/DeviceCMYK": "cmyk", "/DeviceGray": "gray"}.get(cs, cs),
                             "bits": int(bpc or 0)})
            pos += len(chunk)
            tail = buf[-4096:]
    mbs, tbs = boxes["MediaBox"], boxes["TrimBox"]
    if n_pages > len(mbs) == 1:          # one MediaBox on the page tree, inherited by every page
        mbs = mbs * n_pages
    if n_pages > len(tbs) == 1:
        tbs = tbs * n_pages
    pages = [_declared({"MediaBox": mb, **({"TrimBox": tbs[i]} if i < len(tbs) else {})}) for i, mb in enumerate(mbs[:n_pages or None])]
    if len(imgs) != len(pages):      # not one image per page: the scan cannot tell where each one is placed
        return pages, imgs
    for im in imgs:
        if im["page"] - 1 < len(pages):
            mb = pages[im["page"] - 1]["MediaBox"]
            im["ppi"] = (round(im["width"] / ((mb[2] - mb[0]) / 72)), round(im["height"] / ((mb[3] - mb[1]) / 72)))
            im["ppi_assumed"] = True
    return pages, imgs
