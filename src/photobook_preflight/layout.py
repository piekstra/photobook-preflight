"""The layout input: where the text sits on each page, for the safe-area check.

    {"unit": "spread",            # the laid-out unit: "spread" (two pages side by side, the fold in the middle) or "page"
     "size_in": [24, 12],         # the trimmed size of one unit, in inches
     "print_scale": 1.0,          # printed size / laid-out size (optional; e.g. 0.984 for a 12 in layout printed at 30 cm)
     "pages": [
       {"id": "p01", "kind": "interior",                    # "interior" or "cover" (a cover's middle is the spine)
        "blocks": [{"x": 1.0, "y": 0.8, "w": 6.5, "h": 2.0}]}  # each text block, inches from the trim's top left
     ]}

A page layout tool writes this from its own data; the checker reads nothing else about the book.
"""
from __future__ import annotations

import json
import math
from pathlib import Path


def _finite(x, positive=False):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and (x > 0 or not positive)


def validate(layout) -> list:
    bad = []
    if not isinstance(layout, dict):
        return ["the layout is not an object"]
    if layout.get("unit") not in ("spread", "page"):
        bad.append("unit: 'spread' or 'page'")
    size = layout.get("size_in")
    if not (isinstance(size, list) and len(size) == 2 and all(_finite(x, True) for x in size)):
        bad.append("size_in: [width, height] in inches")
    scale = layout.get("print_scale", 1.0)
    if not _finite(scale, True):
        bad.append("print_scale: a positive number")
    pages = layout.get("pages")
    if not isinstance(pages, list):
        return bad + ["pages: a list"]
    for i, p in enumerate(pages):
        if not isinstance(p, dict) or not isinstance(p.get("id"), str):
            bad.append(f"pages[{i}]: needs an id")
            continue
        if p.get("kind", "interior") not in ("interior", "cover"):
            bad.append(f"{p['id']}: kind 'interior' or 'cover'")
        blocks = p.get("blocks", [])
        if blocks is not None and not isinstance(blocks, list):
            bad.append(f"{p['id']}: blocks is a list")
            continue
        for j, b in enumerate(blocks or []):
            if not (isinstance(b, dict) and all(_finite(b.get(k)) for k in ("x", "y")) and all(_finite(b.get(k), True) for k in ("w", "h"))):
                bad.append(f"{p['id']} block {j}: x, y in inches, w and h above 0")
    return bad


def load(path) -> dict:
    """the layout, or ValueError naming what is wrong with it"""
    layout = json.loads(Path(path).read_text())
    bad = validate(layout)
    if bad:
        raise ValueError(f"{path}: " + "; ".join(bad))
    return layout
