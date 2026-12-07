"""The checks: page and cover images, a print PDF, the page count, and text inside the safe area.

Each check adds lines to a Report and cites the spec value it used. A check that relies on a value the vendor's pages
do not settle (status unverified or conflicting) also adds a warning naming it, and a difference from a value the
vendor only recommends is a warning, not a failure. Nothing here decides which printer to use or what a book should
look like; it compares files with what the printer publishes.
"""
from __future__ import annotations

from pathlib import Path

from .images import image_info
from .pdf import BadPDF, pdf_info
from .report import CannotRun
from .specs import geometry, length_in, length_src, recommended, src, status, v


def _close(have, exact):
    return have is not None and abs(have - exact) <= 1


def _mb(n):
    return f"{n / 1e6:.1f} MB"


def caveat(rep, spec, *keys):
    """A warning, once per report, for each value used whose status is unverified or conflicting."""
    for k in keys:
        st = status(spec, k)
        if st not in ("unverified", "conflicting"):
            continue
        line = f"{k} = {v(spec, k)} is {st}"
        if any(i["check"] == "spec caveat" and i["detail"].startswith(line) for i in rep.items):
            continue
        note = (spec.get(k) or {}).get("note")
        rep.add("warn", "spec caveat", line + (f": {note}" if note else "; check it on the vendor's page"), src(spec, k))


def _length_keys(spec, name):
    return [k for k in (f"{name}_in", f"{name}_mm") if k in spec]


def size_check(rep, check, info, file_in, ppi, min_ppi, source):
    """Pixel size within 1 px of file_in at ppi; the effective ppi at that physical size not under min_ppi."""
    w, h = info.get("width"), info.get("height")
    want = (round(file_in[0] * ppi), round(file_in[1] * ppi))
    ok = _close(w, file_in[0] * ppi) and _close(h, file_in[1] * ppi)
    eff = round(min(w / file_in[0], h / file_in[1]), 1) if w and h else None
    if not ok:
        rep.add("fail", check, f"{w} x {h} px, expected {want[0]} x {want[1]} px ({file_in[0]:.3f} x {file_in[1]:.3f} in at {ppi} ppi)", source)
    if eff is not None and min_ppi and eff < min_ppi - 0.5:
        rep.add("fail", check + " ppi", f"{eff} ppi at the printed size, under {min_ppi}", source)
    return ok, eff


def wanted_mode(spec):
    cs = str(v(spec, "colour_space") or "").lower()
    return "cmyk" if "cmyk" in cs else "rgb" if ("rgb" in cs or "p3" in cs) else None


def colour_check(rep, name, info, spec):
    """Colour mode, bit depth and ICC profile against the spec. True when the file raised nothing."""
    n0 = len(rep.items)
    mode, cs_src = wanted_mode(spec), src(spec, "colour_space")
    wrong_mode = bool(mode) and info.get("mode") != mode
    if wrong_mode:
        rep.add("warn" if recommended(spec, "colour_space") else "fail", "colour mode",
                f"{name}: {info.get('mode')}, the printer {'recommends' if recommended(spec, 'colour_space') else 'asks'} {v(spec, 'colour_space')}", cs_src)
    bits = v(spec, "bit_depth")
    if bits and info.get("bits") not in (bits, None):
        rep.add("fail", "bit depth", f"{name}: {info.get('bits')} bits, the printer asks {bits}", src(spec, "bit_depth"))
    icc = info.get("icc")
    if v(spec, "icc_embedded") and not icc:
        rep.add("fail", "ICC profile", f"{name}: no embedded profile; the printer asks for one ({v(spec, 'colour_space')})", src(spec, "icc_embedded"))
    elif icc and not wrong_mode and "srgb" in str(v(spec, "colour_space") or "").lower() and "srgb" not in icc["desc"].lower():
        rep.add("warn", "ICC profile", f"{name}: embedded profile is '{icc['desc']}', not sRGB", cs_src)
    return len(rep.items) == n0


def resolve_ppi(spec, ppi=None):
    if ppi is not None and ppi <= 0:
        raise CannotRun(f"--ppi must be above 0, not {ppi}")
    p = ppi or v(spec, "ppi_recommended") or v(spec, "ppi_min")
    if not p:
        raise CannotRun(f"{spec['key']} publishes no resolution; give the ppi you export at (--ppi)")
    return p


def _geometry(rep, spec, ppi):
    try:
        g = geometry(spec, ppi)
    except ValueError as e:
        raise CannotRun(f"{e}; add it in a spec of your own (--specs DIR) from the printer's template")
    caveat(rep, spec, *_length_keys(spec, "trim"), *_length_keys(spec, "bleed"))
    return g


def check_images(rep, paths, spec, ppi=None, role="interior"):
    """Interior page or spread images (role "interior") or cover sides (role "cover") against the spec's size and colour."""
    ppi = resolve_ppi(spec, ppi)
    min_ppi = v(spec, "ppi_min")
    if role == "cover":
        cover = length_in(spec, "cover_side")
        if cover is None:
            rep.add("info", "cover", f"{spec['key']} publishes no cover file size; covers not checked")
            return
        caveat(rep, spec, *_length_keys(spec, "cover_side"))
        file_in, size_src = tuple(cover), length_src(spec, "cover_side")
    else:
        g = _geometry(rep, spec, ppi)
        file_in, size_src = g["file_in"], length_src(spec, "trim")
        rep.facts["file size expected"] = f"{g['file_px'][0]} x {g['file_px'][1]} px ({g['unit']}, {file_in[0]:.3f} x {file_in[1]:.3f} in with bleed, {ppi} ppi)"
    effs, clean, cap = [], 0, v(spec, "max_file_bytes")
    for p in map(Path, paths):
        try:
            info = image_info(p)
        except (OSError, ValueError) as e:
            rep.add("fail", "image readable", f"{p.name}: {e}")
            continue
        ok, eff = size_check(rep, f"{role} {p.name}", info, file_in, ppi, min_ppi, size_src)
        if eff is not None:
            effs.append(eff)
        if info.get("dpi") and tuple(info["dpi"]) != (ppi, ppi):
            rep.add("warn", "density tag", f"{p.name}: tagged {info['dpi'][0]} x {info['dpi'][1]} dpi; it prints at {eff} ppi")
        clean += colour_check(rep, p.name, info, spec) and ok
        size = p.stat().st_size
        if cap and size > cap:
            rep.add("fail", "file size", f"{p.name}: {_mb(size)}, over {_mb(cap)}", src(spec, "max_file_bytes"))
    if effs:
        rep.add("pass" if clean == len(effs) else "info", f"{role} images", f"{clean} of {len(effs)} clean; {min(effs)} to {max(effs)} ppi at the printed size")


def page_count(rep, spec, pages):
    lo, hi, mult = v(spec, "pages_min"), v(spec, "pages_max"), v(spec, "pages_multiple")
    rep.facts["pages"] = pages
    if lo is None and hi is None:
        rep.add("info", "page count", f"{pages} pages; {spec['key']} publishes no page limits")
        return
    bad = (lo is not None and pages < lo) or (hi is not None and pages > hi) or (mult and pages % mult)
    rule = f"{lo if lo is not None else '?'} to {hi if hi is not None else '?'}" + (f", a multiple of {mult}" if mult else "")
    rep.add("fail" if bad else "pass", "page count", f"{pages} pages; the printer allows {rule}", src(spec, "pages_max") or src(spec, "pages_min"))
    caveat(rep, spec, "pages_min", "pages_max", "pages_multiple")


def _version(s):
    try:
        return tuple(int(x) for x in str(s).split("."))
    except ValueError:
        return None


def pdf_checks(rep, pdf, spec, ppi=None, want_pages=None, backend="auto"):
    """Page size (trim plus bleed), TrimBox, embedded images (size and ppi), colour, PDF version and file size.
    want_pages counts book pages (a spread PDF page is two). Returns pdf_info's result, or None when the file cannot
    be read (a failed check, not an exception)."""
    ppi = resolve_ppi(spec, ppi)
    g = _geometry(rep, spec, ppi)
    pdf = Path(pdf)
    try:
        info = pdf_info(pdf, backend)
    except (BadPDF, OSError) as e:
        rep.add("fail", "PDF readable", f"{pdf.name}: {e}")
        return None
    pages = info["pages"]
    per = 2 if g["unit"] == "spread" else 1
    rep.facts[pdf.name] = f"PDF {info['version']}, {len(pages)} {g['unit']}s, {_mb(info['bytes'])} ({info['backend']})"
    if want_pages is not None:
        n = len(pages) * per
        rep.add("pass" if n == want_pages else "fail", "PDF page count", f"{n} pages ({len(pages)} PDF pages), expected {want_pages}")
    want_pt = (round(g["file_in"][0] * 72, 2), round(g["file_in"][1] * 72, 2))
    off = [i + 1 for i, p in enumerate(pages) if abs((p["MediaBox"][2] - p["MediaBox"][0]) - want_pt[0]) > 0.75
           or abs((p["MediaBox"][3] - p["MediaBox"][1]) - want_pt[1]) > 0.75]
    rep.add("fail" if off else "pass", "PDF page size",
            f"PDF pages {off[:10]} are not {want_pt[0]} x {want_pt[1]} pt" if off else f"every PDF page {want_pt[0]} x {want_pt[1]} pt (trim plus bleed)",
            length_src(spec, "trim"))
    inset = g["bleed_in"] * 72
    if inset and any("TrimBox" in p for p in pages):
        def inset_ok(p):
            mb, tb = p["MediaBox"], p.get("TrimBox")
            return tb is not None and all(abs(d - inset) <= 0.75 for d in (tb[0] - mb[0], tb[1] - mb[1], mb[2] - tb[2], mb[3] - tb[3]))
        bad = [i + 1 for i, p in enumerate(pages) if not inset_ok(p)]
        rep.add("fail" if bad else "pass", "PDF TrimBox", f"PDF pages {bad[:10]} lack a TrimBox inset by the bleed ({inset:.2f} pt) on every side" if bad
                else f"every PDF page has a TrimBox inset by the bleed ({inset:.2f} pt)", length_src(spec, "bleed"))
    imgs = info["images"]
    per_page = {}
    for im in imgs:
        per_page[im["page"]] = per_page.get(im["page"], 0) + 1
    if not imgs:
        rep.add("info", "PDF images", "no embedded images found; resolution not checked")
    elif len(per_page) == len(pages) and set(per_page.values()) == {1}:
        # one image per page: a page exported as one picture, which must fill the page at the target ppi
        wrong = [i["page"] for i in imgs if not (_close(i["width"], g["file_in"][0] * ppi) and _close(i["height"], g["file_in"][1] * ppi))]
        rep.add("fail" if wrong else "pass", "PDF image size",
                f"images on PDF pages {wrong[:10]} are not {g['file_px'][0]} x {g['file_px'][1]} px" if wrong
                else f"{len(imgs)} page images, all {g['file_px'][0]} x {g['file_px'][1]} px")
    else:
        rep.add("info", "PDF image size", f"{len(imgs)} images on {len(per_page)} of {len(pages)} pages: placed pictures, checked by ppi only")
    need = v(spec, "ppi_min") or ppi
    placed = [i for i in imgs if i.get("ppi") and not i.get("ppi_assumed")]
    assumed = [i for i in imgs if i.get("ppi") and i.get("ppi_assumed")]
    ppis = [min(i["ppi"]) for i in (placed or assumed)]
    if imgs and not ppis:
        rep.add("info", "PDF image ppi", "image placement unknown to the byte scan (not one image per page); ppi not checked, use the poppler backend")
    if ppis:
        how = "" if placed else " (the scan assumes each image fills its page)"
        rep.add("pass" if min(ppis) >= need - 1 else "fail", "PDF image ppi", f"{min(ppis)} to {max(ppis)} ppi, needs {need}{how}",
                src(spec, "ppi_min") or src(spec, "ppi_recommended"))
    colours = sorted({i["colour"] for i in imgs})
    mode = wanted_mode(spec)
    ok_spaces = {"rgb": ("rgb", "icc"), "cmyk": ("cmyk", "icc")}.get(mode, ())
    if mode and any(c not in ok_spaces for c in colours):
        rec = recommended(spec, "colour_space")
        rep.add("warn" if rec else "fail", "PDF colour", f"image colour spaces {colours}; the printer {'recommends' if rec else 'asks'} {v(spec, 'colour_space')}",
                src(spec, "colour_space"))
    elif mode == "rgb" and colours == ["rgb"]:
        rep.add("warn", "PDF colour", f"images are untagged DeviceRGB; the printer asks {v(spec, 'colour_space')}, read as sRGB only by convention", src(spec, "colour_space"))
    elif colours:
        rep.add("pass", "PDF colour", f"image colour spaces {colours}")
    vmin = v(spec, "pdf_version_min")
    if vmin and _version(info["version"]) and _version(vmin) and _version(info["version"]) < _version(vmin):
        rep.add("warn", "PDF version", f"the file declares PDF {info['version']}; the printer asks {vmin} or later", src(spec, "pdf_version_min"))
    cap = v(spec, "max_pdf_bytes")
    if cap:
        rep.add("pass" if info["bytes"] <= cap else "fail", "PDF size", f"{_mb(info['bytes'])} (limit {_mb(cap)})", src(spec, "max_pdf_bytes"))
    return info


def check_pdf(rep, pdf, spec, ppi=None, want_pages=None, backend="auto"):
    """A print PDF on its own: pdf_checks, then the page count (a spread PDF page counts as two pages)."""
    info = pdf_checks(rep, pdf, spec, ppi, want_pages, backend)
    if info is None:
        return None
    page_count(rep, spec, len(info["pages"]) * (2 if v(spec, "unit") == "spread" else 1))
    return info


def safe_area(rep, layout, spec):
    """Text blocks against the printer's safe margin from the trim and, where it publishes one, from the fold.

    layout (see layout.py) gives each page's text blocks in inches from the top left of the trimmed page or spread.
    print_scale is the printed size over the laid-out size (1.0 when the book prints at the size it was laid out)."""
    safe, fold_safe = length_in(spec, "safe"), length_in(spec, "fold_safe")
    source = length_src(spec, "safe")
    W, H = layout["size_in"]
    scale = layout.get("print_scale", 1.0)
    spread = layout["unit"] == "spread"
    trim = length_in(spec, "trim")
    if trim:
        want = (2 * trim[0] if spread else trim[0], trim[1])
        if abs(W * scale - want[0]) > 0.02 or abs(H * scale - want[1]) > 0.02:
            rep.add("fail", "layout size", f"the layout prints at {W * scale:.3f} x {H * scale:.3f} in (size_in x print_scale); "
                    f"a {layout['unit']} of this printer is {want[0]:.3f} x {want[1]:.3f} in", length_src(spec, "trim"))
            return
    if safe is None:
        rep.add("info", "safe area", f"{spec['key']} publishes no safe margin; text placement not checked")
        return
    caveat(rep, spec, *_length_keys(spec, "safe"), *_length_keys(spec, "fold_safe"))
    closest, bad, n = [], [], 0
    for page in layout["pages"]:
        cover = page.get("kind") == "cover"
        for b in page.get("blocks") or []:
            x, y, w, h = b["x"], b["y"], b["w"], b["h"]
            n += 1
            edge = min(x, y, W - x - w, H - y - h) * scale
            closest.append((edge, page["id"]))
            if edge < safe - 1e-6:
                bad.append((f"{page['id']}: {edge:.2f} in from the trim (needs {safe:.2f} in)", source))
            if not spread:
                continue
            mid = W / 2
            fold = (0 if x < mid < x + w else min(abs(x - mid), abs(mid - x - w))) * scale
            # a cover's middle is the spine: the trim margin applies there unless the printer gives a fold margin
            need = fold_safe if fold_safe is not None else (safe if cover else None)
            if need is not None and fold < need - 1e-6:
                bad.append((f"{page['id']}: {fold:.2f} in from the {'spine' if cover else 'fold'} (needs {need:.2f} in)",
                            length_src(spec, "fold_safe") or source))
    closest.sort()
    rep.facts["text blocks"] = n
    rep.facts["closest text to the trim"] = f"{closest[0][0]:.2f} in ({closest[0][1]})" if closest else "n/a"
    for msg, s in bad:
        rep.add("fail", "safe area", msg, s)
    if spread and fold_safe is None and any(p.get("kind") != "cover" and p.get("blocks") for p in layout["pages"]):
        rep.add("info", "safe area", f"{spec['key']} publishes no margin at the fold; distance from the fold not checked")
    if not bad:
        rep.add("pass", "safe area", f"all {n} text blocks at least {safe:.2f} in from the trim"
                + (f" and {fold_safe:.2f} in from the fold" if fold_safe is not None and spread else ""), source)
