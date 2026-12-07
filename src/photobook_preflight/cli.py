"""photobook-preflight: check photo book files against the printer's published spec before uploading them.

    photobook-preflight printers                         the bundled printer specs
    photobook-preflight show prestophoto-seamless-layflat-12x12
    photobook-preflight check PRINTER --pdf interior.pdf [--covers front.jpg back.jpg] [--layout layout.json]
    photobook-preflight check PRINTER --images spreads/*.jpg [--ppi 300] [--format json] [--out report.md]

Exit codes: 0 no failed check (warnings allowed), 1 a check failed, 2 could not run (unknown printer, missing file, a
value the printer does not publish and you did not give).
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

from . import __version__
from . import checks, layout as layout_mod, specs
from .pdf import MissingTool
from .report import CannotRun, Report


def _printers(args):
    return specs.load_printers(args.specs or ())


def cmd_printers(args):
    ps = _printers(args)
    if args.json:
        print(json.dumps([{"key": k, "aliases": s.get("aliases", []), "vendor": s["vendor"], "product": s["product"],
                           "checked": s["checked"], "unit": specs.v(s, "unit")} for k, s in ps.items()], indent=1))
        return 0
    for k, s in ps.items():
        al = f" ({', '.join(s['aliases'])})" if s.get("aliases") else ""
        print(f"{k}{al}: {s['vendor']}, {s['product']} [{specs.v(s, 'unit')}s; checked {s['checked']}]")
    return 0


def cmd_show(args):
    s = specs.resolve(_printers(args), args.printer)
    if args.json:
        print(json.dumps({k: x for k, x in s.items() if k != "_file"}, indent=1))
        return 0
    print(f"{s['key']}: {s['vendor']}, {s['product']} (checked {s['checked']})")
    for k, x in s.items():
        if isinstance(x, dict):
            note = f"  [{x['note']}]" if x.get("note") else ""
            print(f"  {k:<18} {json.dumps(x['v']):<28} {x['status']:<11} {x['src']}{note}")
    return 0


def cmd_check(args):
    s = specs.resolve(_printers(args), args.printer)
    if not (args.pdf or args.images or args.covers or args.layout):
        raise CannotRun("nothing to check: give --pdf, --images, --covers or --layout")
    for f in [*(args.pdf or []), *(args.images or []), *(args.covers or []), *([args.layout] if args.layout else [])]:
        if not Path(f).exists():
            raise CannotRun(f"{f} not found")
    rep = Report(args.pdf[0] if args.pdf else args.images[0] if args.images else args.layout or args.covers[0], s["key"], args.subject)
    for pdf in args.pdf or []:
        checks.check_pdf(rep, pdf, s, args.ppi, args.pages, args.pdf_backend)
    if args.images:
        checks.check_images(rep, args.images, s, args.ppi, "interior")
        if not args.pdf:
            n = len(args.images) * (2 if specs.v(s, "unit") == "spread" else 1)
            checks.page_count(rep, s, args.pages or n)
    if args.covers:
        checks.check_images(rep, args.covers, s, args.ppi, "cover")
    if args.layout:
        try:
            lay = layout_mod.load(args.layout)
        except (OSError, ValueError) as e:
            raise CannotRun(f"layout: {e}")
        checks.safe_area(rep, lay, s)
    return rep


def positive(s):
    try:
        n = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {s!r}")
    if n <= 0:
        raise argparse.ArgumentTypeError(f"must be above 0: {n}")
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="photobook-preflight", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--version", action="version", version=f"photobook-preflight {__version__}")
    ap.add_argument("--specs", action="append", metavar="DIR", help="another folder of printer specs (repeatable; same key replaces)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("printers", help="list the printer specs")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="every value of one printer's spec, with its source")
    p.add_argument("printer")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("check", help="check files against a printer's spec")
    p.add_argument("printer", help="printer key or alias (see `printers`)")
    p.add_argument("--pdf", nargs="+", help="print PDF(s): page size, TrimBox, images, colour, version, size, page count")
    p.add_argument("--images", nargs="+", help="interior page or spread images (JPEG, PNG; others need Pillow)")
    p.add_argument("--covers", nargs="+", help="cover side images")
    p.add_argument("--layout", help="text placement JSON for the safe-area check (see layout.py)")
    p.add_argument("--ppi", type=positive, help="the resolution you export at (default: the printer's recommended or minimum ppi)")
    p.add_argument("--pages", type=positive, help="the book's page count, when the files do not show it")
    p.add_argument("--pdf-backend", choices=("auto", "poppler", "scan"), default="auto",
                   help="how PDFs are read: poppler's pdfinfo and pdfimages when installed (auto), or a byte scan that needs nothing")
    p.add_argument("--subject", help="a name for the report title")
    p.add_argument("--format", choices=("md", "json"), default="md")
    p.add_argument("--json", action="store_true", help="the same as --format json")
    p.add_argument("--out", type=Path, help="write the report here")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "printers":
            return cmd_printers(args)
        if args.cmd == "show":
            return cmd_show(args)
        rep = cmd_check(args)
    except KeyError as e:
        print(f"photobook-preflight: unknown printer {e}; see `photobook-preflight printers`", file=sys.stderr)
        return 2
    except (CannotRun, MissingTool, ValueError, OSError) as e:
        print(f"photobook-preflight: {e}", file=sys.stderr)
        return 2
    except Exception:   # a bug: keep the traceback, and the exit code that says "could not run", not "a check failed"
        traceback.print_exc()
        return 2
    fmt = "json" if args.json else args.format
    text = json.dumps(rep.as_dict(), indent=1) if fmt == "json" else rep.markdown()
    if args.out:
        try:
            args.out.write_text(text)
        except OSError as e:
            print(f"photobook-preflight: cannot write {args.out}: {e}; the report follows", file=sys.stderr)
            print(text)
            return 2
        print(f"wrote {args.out}: {rep.status}")
    else:
        print(text)
    return 1 if rep.status == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
