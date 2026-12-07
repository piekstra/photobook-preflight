"""Tests on the invented files in tests/fixtures (see make_fixtures.py). Standard library only."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from photobook_preflight import checks, layout, specs  # noqa: E402
from photobook_preflight.cli import main  # noqa: E402
from photobook_preflight.images import image_info  # noqa: E402
from photobook_preflight.pdf import BadPDF, MissingTool, parse_pdfimages_list, parse_pdfinfo_boxes, pdf_info  # noqa: E402
from photobook_preflight.report import CannotRun, Report  # noqa: E402

FX = ROOT / "tests" / "fixtures"
POPPLER = bool(shutil.which("pdfinfo") and shutil.which("pdfimages"))
PRESTO = "prestophoto-seamless-layflat-12x12"


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main([str(a) for a in argv])
        except SystemExit as e:          # argparse refuses an argument
            code = e.code
    return code, out.getvalue(), err.getvalue()


def run_json(*argv):
    code, out, err = run(*argv, "--json")
    return code, json.loads(out) if out.strip() else None, err


def levels(report, check):
    return [c["level"] for c in report["checks"] if c["check"] == check]


class Specs(unittest.TestCase):
    def test_every_bundled_spec_is_well_formed(self):
        ps = specs.load_printers()
        self.assertGreaterEqual(len(ps), 4)
        for key, s in ps.items():
            self.assertEqual(specs.validate(s), [], key)
            self.assertEqual(Path(s["_file"]).stem, key)

    def test_validate_names_each_problem(self):
        bad = {"key": "x", "vendor": "V", "product": "P", "checked": "2026-01-01",
               "unit": {"v": "sheet", "src": "https://example.com", "status": "vendor"},
               "bleed_in": {"v": 0.1, "src": "the template", "status": "vendor"},
               "safe_in": {"v": 0.2, "src": "half the bleed", "status": "derived"},
               "pages_min": {"v": 4, "src": "not published", "status": "unknown"},
               "pages_max": 100,
               "trim_in": {"v": 12, "src": "https://example.com", "status": "vendor"},
               "ppi_min": {"v": 299.5, "src": "https://example.com", "status": "vendor"},
               "colour_space": {"v": "sRGB", "src": "https://example.com", "status": "vendor", "rule": "maybe"}}
        problems = specs.validate(bad)
        for frag in ("unit:", "bleed_in: a vendor value needs the vendor URL", "safe_in: a derived value's src",
                     "pages_min: unknown but has a value", "pages_max: not {v, src, status}", "trim_in: [width, height]",
                     "ppi_min: a whole number", "colour_space: rule"):
            self.assertTrue(any(frag in p for p in problems), (frag, problems))

    def test_aliases_and_unknown_names(self):
        ps = specs.load_printers()
        self.assertEqual(specs.resolve(ps, "presto12")["key"], PRESTO)
        with self.assertRaises(KeyError):
            specs.resolve(ps, "nope")

    def test_geometry(self):
        ps = specs.load_printers()
        g = specs.geometry(ps[PRESTO], 300)
        self.assertEqual(g["file_px"], (3675, 3675))
        g = specs.geometry(ps["saal-professional-line-12x12"], 300)
        self.assertEqual(g["file_px"], (7247, 3647))       # 24 x 12 in plus 2 mm on each outer edge
        g = specs.geometry(ps["saal-professional-line-30x30"], 300)
        self.assertEqual(g["file_px"], (7134, 3591))

    def test_extra_spec_folder_replaces_a_key(self):
        with tempfile.TemporaryDirectory() as d:
            s = dict(specs.load_printers()[PRESTO])
            s.pop("_file")
            s["pages_max"] = {"v": 2, "src": "https://example.com/own-template", "status": "vendor"}
            (Path(d) / "mine.json").write_text(json.dumps(s))
            self.assertEqual(specs.v(specs.load_printers([d])[PRESTO], "pages_max"), 2)
            code, rep, _ = run_json("--specs", d, "check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf")
            self.assertEqual(code, 1)
            self.assertEqual(levels(rep, "page count"), ["fail"])

    def test_malformed_spec_files_cannot_run(self):
        for content in ("[1, 2]", "{not json", json.dumps({"vendor": "V"})):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "x.json").write_text(content)
                code, _, err = run("--specs", d, "printers")
                self.assertEqual(code, 2, content)
                self.assertIn("x.json", err)
        self.assertEqual(run("--specs", FX / "missing-folder", "printers")[0], 2)


class Images(unittest.TestCase):
    def test_jpeg_header(self):
        i = image_info(FX / "page_12in_ok.jpg")
        self.assertEqual((i["width"], i["height"], i["mode"], i["bits"], i["dpi"]), (3675, 3675, "rgb", 8, (300, 300)))
        self.assertEqual(i["icc"]["desc"], "sRGB IEC61966-2.1")
        self.assertEqual(image_info(FX / "page_12in_cmyk.jpg")["mode"], "cmyk")

    def test_png_header(self):
        i = image_info(FX / "page_12in_72dpi.png")
        self.assertEqual((i["width"], i["height"], i["mode"], i["dpi"]), (3675, 3675, "rgb", (72, 72)))

    def test_truncated_and_foreign_files_are_value_errors(self):
        with self.assertRaises(ValueError):
            image_info(FX / "truncated.jpg")
        with self.assertRaises(ValueError):
            image_info(FX / "layout_ok.json")


class Pdf(unittest.TestCase):
    def test_poppler_output_parsing(self):
        boxes = parse_pdfinfo_boxes((FX / "pdfinfo_boxes.txt").read_text())
        self.assertEqual(len(boxes), 3)
        self.assertEqual(boxes[0], {"MediaBox": [0.0, 0.0, 882.0, 882.0], "TrimBox": [9.0, 9.0, 873.0, 873.0]})
        self.assertEqual(boxes[2], {"MediaBox": [0.0, 0.0, 882.0, 882.0]})
        imgs = parse_pdfimages_list((FX / "pdfimages_list.txt").read_text())
        self.assertEqual([(i["page"], i["width"], i["ppi"]) for i in imgs], [(1, 3675, (300, 300)), (2, 1838, (300, 300))])

    def test_scan_backend(self):
        i = pdf_info(FX / "pages_12in_ok.pdf", "scan")
        self.assertEqual((i["version"], len(i["pages"]), len(i["images"])), ("1.7", 4, 4))
        self.assertEqual(i["pages"][0]["TrimBox"], [9.0, 9.0, 873.0, 873.0])
        self.assertEqual((i["images"][0]["colour"], i["images"][0]["ppi"]), ("icc", (300, 300)))

    def test_scan_inherits_a_page_tree_media_box(self):
        i = pdf_info(FX / "pages_12in_inherited.pdf", "scan")
        self.assertEqual([p["MediaBox"] for p in i["pages"]], [[0.0, 0.0, 882.0, 882.0]] * 4)

    @unittest.skipUnless(POPPLER, "poppler not installed")
    def test_backends_agree(self):
        for name in ("pages_12in_ok.pdf", "pages_12in_untagged.pdf", "pages_12in_bad.pdf", "pages_12in_notrim.pdf",
                     "pages_12in_inherited.pdf", "spreads_12in_ok.pdf"):
            a, b = pdf_info(FX / name, "poppler"), pdf_info(FX / name, "scan")
            self.assertEqual(a["pages"], b["pages"], name)       # boxes, TrimBox included
            self.assertEqual([(i["width"], i["height"], i["colour"], i["ppi"]) for i in a["images"]],
                             [(i["width"], i["height"], i["colour"], i["ppi"]) for i in b["images"]], name)

    def test_unreadable_pdf_is_bad_pdf(self):
        for backend in ("scan",) + (("poppler",) if POPPLER else ()):
            for name in ("not_a.pdf", "no_header.pdf"):
                with self.assertRaises(BadPDF, msg=(backend, name)):
                    pdf_info(FX / name, backend)

    def test_unknown_backend(self):
        with self.assertRaises(ValueError):
            pdf_info(FX / "pages_12in_ok.pdf", "magic")

    def test_missing_poppler_is_missing_tool(self):
        real = shutil.which
        try:
            shutil.which = lambda name: None
            with self.assertRaises(MissingTool):
                pdf_info(FX / "pages_12in_ok.pdf", "poppler")
            code, _, err = run("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", "--pdf-backend", "poppler")
            self.assertEqual(code, 2)
            self.assertIn("not installed", err)
        finally:
            shutil.which = real


class CheckPdf(unittest.TestCase):
    def test_good_pdf_passes(self):
        for backend in ("scan",) + (("poppler",) if POPPLER else ()):
            code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", "--pdf-backend", backend)
            self.assertEqual((code, rep["status"]), (0, "pass"), (backend, rep["checks"]))
            for check in ("PDF page size", "PDF TrimBox", "PDF image size", "PDF image ppi", "PDF colour", "PDF size", "page count"):
                self.assertEqual(levels(rep, check), ["pass"], (backend, check))
            self.assertEqual(rep["facts"]["pages"], 4)

    def test_untagged_rgb_warns(self):
        code, rep, _ = run_json("check", "presto12", "--pdf", FX / "pages_12in_untagged.pdf", "--pdf-backend", "scan")
        self.assertEqual((code, rep["status"]), (0, "warn"))
        self.assertEqual(levels(rep, "PDF colour"), ["warn"])

    def test_bad_pdf_fails_each_check(self):
        code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_bad.pdf", "--pdf-backend", "scan")
        self.assertEqual((code, rep["status"]), (1, "fail"))
        for check in ("PDF page size", "PDF image size", "PDF image ppi", "page count"):
            self.assertEqual(levels(rep, check), ["fail"], check)
        self.assertEqual(levels(rep, "PDF colour"), ["warn"])            # CMYK: PrestoPhoto recommends sRGB
        self.assertEqual(levels(rep, "PDF version"), ["warn"])           # 1.4, under the 1.5 asked for
        self.assertEqual(levels(rep, "PDF TrimBox"), [])          # no page has one: nothing to compare

    def test_unreadable_pdf_is_a_failed_check(self):
        for name in ("not_a.pdf", "no_header.pdf"):
            code, rep, _ = run_json("check", PRESTO, "--pdf", FX / name, "--pdf-backend", "scan")
            self.assertEqual(code, 1, name)
            self.assertEqual(levels(rep, "PDF readable"), ["fail"])
            self.assertEqual(levels(rep, "page count"), [])

    def test_expected_page_count(self):
        code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", "--pages", "6", "--pdf-backend", "scan")
        self.assertEqual(code, 1)
        self.assertEqual(levels(rep, "PDF page count"), ["fail"])

    def test_spread_pdf_counts_two_pages_a_spread(self):
        for backend in ("scan",) + (("poppler",) if POPPLER else ()):
            code, rep, _ = run_json("check", "saal12", "--pdf", FX / "spreads_12in_ok.pdf", "--ppi", "300", "--pages", "26", "--pdf-backend", backend)
            self.assertEqual(levels(rep, "PDF page count"), ["pass"], backend)
            self.assertEqual(levels(rep, "page count"), ["pass"], backend)
            self.assertEqual(levels(rep, "PDF page size"), ["pass"], backend)
            self.assertEqual(levels(rep, "PDF image size"), ["pass"], backend)
            self.assertEqual((code, rep["status"]), (0, "warn"), backend)    # the bleed is unverified

    def test_no_trim_box_passes_on_every_backend(self):
        for backend in ("scan", "auto"):
            code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_notrim.pdf", "--pdf-backend", backend)
            self.assertEqual((code, rep["status"]), (0, "pass"), (backend, rep["checks"]))
            self.assertEqual(levels(rep, "PDF TrimBox"), [])

    def test_placed_pictures(self):
        if POPPLER:
            code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_placed.pdf", "--pdf-backend", "poppler")
            self.assertEqual(levels(rep, "PDF image size"), ["info"])
            self.assertEqual(levels(rep, "PDF image ppi"), ["pass"])      # 1838 px across 6.125 in is 300 ppi
            self.assertEqual(code, 0)
        code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_placed.pdf", "--pdf-backend", "scan")
        self.assertEqual(levels(rep, "PDF image ppi"), ["info"])          # the scan cannot tell the placement
        self.assertEqual(code, 0)

    def test_recommended_colour_warns_required_colour_fails(self):
        code, rep, _ = run_json("check", PRESTO, "--pdf", FX / "pages_12in_cmyk.pdf", "--pdf-backend", "scan")
        self.assertEqual((code, levels(rep, "PDF colour")), (0, ["warn"]))
        code, rep, _ = run_json("check", PRESTO, "--images", FX / "page_12in_cmyk.jpg", "--pages", "4")
        self.assertEqual((code, levels(rep, "colour mode")), (0, ["warn"]))
        code, rep, _ = run_json("check", "saal12", "--ppi", "300", "--images", FX / "spread_12in_ok.jpg", "--pages", "26")
        self.assertEqual(levels(rep, "colour mode"), [])
        with tempfile.TemporaryDirectory() as d:
            s = dict(specs.load_printers()[PRESTO])
            s.pop("_file")
            s["colour_space"] = {"v": "sRGB", "src": "https://example.com/strict", "status": "vendor"}
            (Path(d) / "strict.json").write_text(json.dumps(s))
            code, rep, _ = run_json("--specs", d, "check", PRESTO, "--images", FX / "page_12in_cmyk.jpg", "--pages", "4")
            self.assertEqual((code, levels(rep, "colour mode")), (1, ["fail"]))


class CheckImages(unittest.TestCase):
    def test_good_pages_and_cover(self):
        code, rep, _ = run_json("check", PRESTO, "--images", *[FX / "page_12in_ok.jpg"] * 4, "--covers", FX / "cover_12in_ok.jpg")
        self.assertEqual((code, rep["status"]), (0, "pass"), rep["checks"])
        self.assertEqual(levels(rep, "interior images"), ["pass"])
        self.assertEqual(levels(rep, "cover images"), ["pass"])

    def test_wrong_size_colour_and_profile(self):
        code, rep, _ = run_json("check", PRESTO, "--images", FX / "page_12in_small.jpg", FX / "page_12in_cmyk.jpg",
                                FX / "page_12in_adobergb.jpg", FX / "page_12in_72dpi.png", FX / "truncated.jpg")
        self.assertEqual(code, 1)
        self.assertEqual(levels(rep, "interior page_12in_small.jpg"), ["fail"])
        self.assertEqual(levels(rep, "colour mode"), ["warn"])           # PrestoPhoto recommends sRGB
        self.assertEqual(levels(rep, "ICC profile"), ["warn"])
        self.assertEqual(levels(rep, "density tag"), ["warn"])
        self.assertEqual(levels(rep, "image readable"), ["fail"])
        self.assertEqual(levels(rep, "page count"), ["pass"])     # 5 single pages, 4 to 100

    def test_cover_against_interior_size_fails(self):
        code, rep, _ = run_json("check", PRESTO, "--covers", FX / "page_12in_ok.jpg")
        self.assertEqual(code, 1)
        self.assertEqual(levels(rep, "cover page_12in_ok.jpg"), ["fail"])

    def test_printer_without_a_resolution_needs_ppi(self):
        code, _, err = run("check", "saal12", "--images", FX / "spread_12in_ok.jpg")
        self.assertEqual(code, 2)
        self.assertIn("--ppi", err)
        code, rep, _ = run_json("check", "saal12", "--images", *[FX / "spread_12in_ok.jpg"] * 13, "--ppi", "300")
        self.assertEqual(rep["status"], "warn", rep["checks"])    # the bleed is unverified
        self.assertEqual(code, 0)
        self.assertEqual(levels(rep, "spec caveat"), ["warn"])
        self.assertEqual(rep["facts"]["pages"], 26)
        self.assertEqual(levels(rep, "cover"), [])


class SafeArea(unittest.TestCase):
    def test_layout_inside_the_margins(self):
        code, rep, _ = run_json("check", PRESTO, "--layout", FX / "layout_ok.json")
        self.assertEqual(code, 0)
        self.assertEqual(levels(rep, "safe area"), ["pass"])
        self.assertEqual(levels(rep, "spec caveat"), ["warn"])    # PrestoPhoto's pages disagree on the margin
        self.assertEqual(rep["facts"]["text blocks"], 3)

    def test_layout_near_trim_fold_and_spine(self):
        code, rep, _ = run_json("check", PRESTO, "--layout", FX / "layout_bad.json")
        self.assertEqual(code, 1)
        details = [c["detail"] for c in rep["checks"] if c["check"] == "safe area" and c["level"] == "fail"]
        self.assertEqual(len(details), 3, details)
        self.assertTrue(any(d.startswith("s01: 0.10 in from the trim") for d in details))
        self.assertTrue(any(d.startswith("s02: 0.10 in from the fold") for d in details))
        self.assertTrue(any(d.startswith("cover: 0.00 in from the spine") for d in details))

    def test_print_scale_and_layout_size(self):
        saal30 = specs.load_printers()["saal-professional-line-30x30"]
        lay = json.loads((FX / "layout_ok.json").read_text())       # laid out at 24 x 12 in
        rep = Report("x", "saal30")
        checks.safe_area(rep, lay, saal30)
        self.assertEqual([i["level"] for i in rep.items if i["check"] == "layout size"], ["fail"])
        lay["print_scale"] = 0.984                                   # printed at 30 cm
        rep = Report("x", "saal30")
        checks.safe_area(rep, lay, saal30)
        self.assertEqual(rep.status, "pass", rep.items)
        self.assertTrue(rep.facts["closest text to the trim"].startswith("0.98 in"))   # 1 in laid out, printed at 0.984
        code, rep, _ = run_json("check", "presto10", "--layout", FX / "layout_ok.json")
        self.assertEqual((code, levels(rep, "layout size")), (1, ["fail"]))

    def test_no_fold_margin_is_said(self):
        rep = Report("x", "saal")
        checks.safe_area(rep, json.loads((FX / "layout_ok.json").read_text()), specs.load_printers()["saal-professional-line-12x12"])
        self.assertTrue(any(i["level"] == "info" and "fold" in i["detail"] for i in rep.items))
        self.assertEqual(rep.status, "pass")

    def test_invalid_layout_cannot_run(self):
        self.assertTrue(layout.validate(json.loads((FX / "layout_invalid.json").read_text())))
        code, _, err = run("check", PRESTO, "--layout", FX / "layout_invalid.json")
        self.assertEqual(code, 2)
        self.assertIn("unit", err)
        base = {"unit": "spread", "size_in": [24, 12], "pages": []}
        for page in ({"id": "a", "blocks": 5}, {"id": "a", "blocks": [{"x": 1, "y": 1, "w": -2, "h": 1}]},
                     {"id": "a", "blocks": [{"x": float("nan"), "y": 1, "w": 2, "h": 1}]}):
            self.assertTrue(layout.validate({**base, "pages": [page]}), page)


class Cli(unittest.TestCase):
    def test_printers_and_show(self):
        code, out, _ = run("printers")
        self.assertEqual(code, 0)
        self.assertIn(PRESTO, out)
        code, out, _ = run("printers", "--json")
        self.assertIn(PRESTO, [p["key"] for p in json.loads(out)])
        code, out, _ = run("show", "presto12")
        self.assertEqual(code, 0)
        self.assertIn("https://www.prestophoto.com/help/12x12+Seamless+Layflat+Photo+Book", out)
        code, out, _ = run("show", "saal30", "--json")
        self.assertEqual(json.loads(out)["trim_mm"]["v"], [300.0, 300.0])

    def test_could_not_run(self):
        for bad in (("--ppi", "0"), ("--ppi", "-300"), ("--pages", "0"), ("--ppi", "abc")):
            self.assertEqual(run("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", *bad)[0], 2, bad)
        self.assertEqual(run("check", "nope", "--pdf", FX / "pages_12in_ok.pdf")[0], 2)
        self.assertEqual(run("show", "nope")[0], 2)
        self.assertEqual(run("check", PRESTO)[0], 2)
        code, _, err = run("check", PRESTO, "--pdf", FX / "missing.pdf")
        self.assertEqual(code, 2)
        self.assertIn("not found", err)

    def test_markdown_report_and_out(self):
        code, out, _ = run("check", PRESTO, "--pdf", FX / "pages_12in_bad.pdf", "--pdf-backend", "scan", "--subject", "Test book")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("## Preflight: Test book for prestophoto-seamless-layflat-12x12: FAIL"))
        with tempfile.TemporaryDirectory() as d:
            code, out, _ = run("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", "--pdf-backend", "scan", "--out", Path(d) / "r.md")
            self.assertEqual((code, out.strip()), (0, f"wrote {Path(d) / 'r.md'}: pass"))
            self.assertIn("| pass | PDF page size |", (Path(d) / "r.md").read_text())
            code, out, err = run("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf", "--pdf-backend", "scan", "--out", d)
            self.assertEqual(code, 2)
            self.assertIn("## Preflight", out)

    def test_module_entry_point(self):
        import subprocess
        r = subprocess.run([sys.executable, "-m", "photobook_preflight", "printers"], capture_output=True, text=True,
                           env={"PYTHONPATH": str(ROOT / "src")})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(PRESTO, r.stdout)

    def test_a_bug_exits_2_not_1(self):
        real = checks.check_pdf
        try:
            checks.check_pdf = lambda *a, **k: 1 / 0
            code, _, err = run("check", PRESTO, "--pdf", FX / "pages_12in_ok.pdf")
        finally:
            checks.check_pdf = real
        self.assertEqual(code, 2)
        self.assertIn("ZeroDivisionError", err)

    def test_report_rejects_unknown_level(self):
        with self.assertRaises(ValueError):
            Report("x", "p").add("fatal", "c", "d")
        with self.assertRaises(CannotRun):
            checks.resolve_ppi({"key": "k"})


if __name__ == "__main__":
    unittest.main()
