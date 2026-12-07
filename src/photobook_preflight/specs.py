"""Printer specs as data: one JSON file per printer product, every value with its source and how sure it is.

A spec file looks like this:

    {"key": "prestophoto-seamless-layflat-12x12", "aliases": ["presto12"], "vendor": "PrestoPhoto",
     "product": "12x12 Seamless Layflat photo book", "checked": "2026-12-07",
     "unit": {"v": "page", "src": "https://...", "status": "vendor"},
     "trim_in": {"v": [12, 12], "src": "https://...", "status": "vendor"}, ...}

Each value is {"v": value, "src": where it comes from, "status": ...}, with optional "note" and "rule":

    vendor       stated on the vendor page in src (as of "checked")
    derived      computed from vendor values; src starts "derived:" and shows how
    conflicting  the vendor's own pages disagree; v is the value on the page most specific to the product, src names
                 both pages and note gives the other value
    unverified   not readable on the vendor's pages (a search-result excerpt, a page that would not load, a table only
                 the vendor's templates or scripts show); note says where it came from; check it before ordering
    unknown      not published; v is null

"rule": "recommended" marks a value the vendor recommends rather than requires: a file that differs gets a warning,
not a failure. Lengths are given in the vendor's own unit, as <name>_in or <name>_mm; file limits in bytes. Nothing in
a spec is a choice made for one book.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

BUNDLED = Path(__file__).resolve().parent / "printers"
STATUSES = {"vendor", "derived", "conflicting", "unverified", "unknown"}
PLAIN = {"key", "aliases", "vendor", "product", "checked", "notes", "_file"}     # descriptive fields, not {v, src, status}
VALUE_KEYS = {"v", "src", "status", "note", "rule"}
URL = re.compile(r"https?://\S+")
PAIRS = {"trim_in", "trim_mm", "cover_side_in", "cover_side_mm"}                  # [width, height], positive
LENGTHS = {"bleed_in", "bleed_mm", "safe_in", "safe_mm", "fold_safe_in", "fold_safe_mm", "fold_trim_in", "fold_trim_mm"}
COUNTS = {"ppi_recommended", "ppi_min", "pages_min", "pages_max", "pages_multiple", "bit_depth", "max_file_bytes", "max_pdf_bytes"}


def v(spec, key, default=None):
    x = spec.get(key)
    return x.get("v", default) if isinstance(x, dict) else default


def src(spec, key):
    x = spec.get(key)
    return x.get("src") if isinstance(x, dict) else None


def status(spec, key):
    x = spec.get(key)
    return x.get("status") if isinstance(x, dict) else None


def recommended(spec, key):
    x = spec.get(key)
    return isinstance(x, dict) and x.get("rule") == "recommended"


def length_in(spec, name):
    """<name>_in, or <name>_mm in inches; a pair stays a pair. None when neither is given or the value is unknown."""
    if v(spec, f"{name}_in") is not None:
        return v(spec, f"{name}_in")
    mm = v(spec, f"{name}_mm")
    if mm is None:
        return None
    return [x / 25.4 for x in mm] if isinstance(mm, list) else mm / 25.4


def length_src(spec, name):
    return src(spec, f"{name}_in") or src(spec, f"{name}_mm")


def _number(x, positive=True):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and (x > 0 if positive else x >= 0)


def validate(spec) -> list:
    """Problems with one spec's shape; an empty list means it is well formed."""
    if not isinstance(spec, dict):
        return ["the spec is not a JSON object"]
    bad = []
    for k in ("key", "vendor", "product", "checked"):
        if not isinstance(spec.get(k), str) or not spec[k]:
            bad.append(f"{k}: missing")
    if not isinstance(spec.get("aliases", []), list) or not all(isinstance(a, str) for a in spec.get("aliases", [])):
        bad.append("aliases: a list of names")
    for k, x in spec.items():
        if k in PLAIN:
            continue
        if not isinstance(x, dict) or set(x) - VALUE_KEYS or not {"v", "src", "status"} <= set(x):
            bad.append(f"{k}: not {{v, src, status}}")
            continue
        st, s, val = x["status"], x["src"], x["v"]
        if st not in STATUSES:
            bad.append(f"{k}: status {st!r}")
        if not isinstance(s, str) or not s.strip():
            bad.append(f"{k}: no source")
        elif st in ("vendor", "conflicting", "unverified") and not URL.search(s):
            bad.append(f"{k}: a {st} value needs the vendor URL in src")
        elif st == "derived" and not s.startswith("derived:"):
            bad.append(f"{k}: a derived value's src starts with 'derived:'")
        if x.get("rule") not in (None, "required", "recommended"):
            bad.append(f"{k}: rule 'required' or 'recommended'")
        if st == "unknown":
            if val is not None:
                bad.append(f"{k}: unknown but has a value")
            continue
        if k in PAIRS and not (isinstance(val, list) and len(val) == 2 and all(_number(n) for n in val)):
            bad.append(f"{k}: [width, height], positive numbers")
        elif k in LENGTHS and not _number(val, positive=False):
            bad.append(f"{k}: a number, 0 or more")
        elif k in COUNTS and not (isinstance(val, int) and not isinstance(val, bool) and val > 0):
            bad.append(f"{k}: a whole number above 0")
    if v(spec, "unit") not in ("page", "spread"):
        bad.append("unit: 'page' or 'spread'")
    return bad


def load_printers(extra_dirs=()) -> dict:
    """Every spec in the bundled printers/ folder, then in extra_dirs (a later file with the same key replaces an earlier
    one). ValueError naming the file when one is not valid JSON or not a well-formed spec."""
    out = {}
    for d in (BUNDLED, *map(Path, extra_dirs)):
        if not Path(d).is_dir():
            raise ValueError(f"{d}: not a folder of printer specs")
        for f in sorted(Path(d).glob("*.json")):
            try:
                spec = json.loads(f.read_text())
            except ValueError as e:
                raise ValueError(f"{f}: not JSON ({e})")
            problems = validate(spec)
            if problems:
                raise ValueError(f"{f}: " + "; ".join(problems))
            spec["_file"] = str(f)
            out[spec["key"]] = spec
    return out


def resolve(printers, name):
    if name in printers:
        return printers[name]
    for spec in printers.values():
        if name in spec.get("aliases", []):
            return spec
    raise KeyError(name)


def geometry(spec, ppi):
    """The size of one upload file (a page or a spread, with bleed) in inches and in pixels at ppi.

    A spread is two trimmed pages side by side with the bleed around the outside, none at the fold."""
    trim, bleed = length_in(spec, "trim"), length_in(spec, "bleed")
    if trim is None:
        raise ValueError(f"{spec['key']} publishes no trim size")
    if bleed is None:
        raise ValueError(f"{spec['key']} publishes no bleed")
    across = 2 if v(spec, "unit") == "spread" else 1
    file_in = (across * trim[0] + 2 * bleed, trim[1] + 2 * bleed)
    return {"unit": v(spec, "unit"), "trim_in": trim, "bleed_in": bleed, "file_in": file_in,
            "file_px": (round(file_in[0] * ppi), round(file_in[1] * ppi)), "ppi": ppi}
