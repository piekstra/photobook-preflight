# photobook-preflight

Check photo book files against a printer's published spec before you upload them: page and spread images, the print
PDF, cover files, the page count, and where the text sits relative to the trim and the fold.

Every rule it checks comes from a printer spec file in which each value carries the vendor page it was read from and
how sure that reading is. A report line cites the value it used, so a failure can be checked against the vendor's own
words.

Unofficial; not affiliated with or endorsed by PrestoPhoto, Saal Digital or any other printer named here.

## Install

Python 3.9 or later, no dependencies. [poppler](https://poppler.freedesktop.org/) (`pdfinfo`, `pdfimages`) is used
for PDFs when it is installed; without it a byte scan of the file reads the same page boxes and images for the simple
PDFs that layout tools and image exporters write. Pillow is needed only for image formats other than JPEG and PNG.

```sh
pip install git+https://github.com/storybook-kit/photobook-preflight@v0.1.1    # a release tag, or a commit
photobook-preflight --help          # or: python -m photobook_preflight --help
```

## Use

```sh
photobook-preflight printers                                   # the bundled specs
photobook-preflight show presto12                              # every value, with its source and status
photobook-preflight check presto12 --pdf interior.pdf --covers front.jpg back.jpg --layout layout.json
photobook-preflight check saal12 --images spreads/*.jpg --ppi 300 --json --out report.json
```

| Option | Meaning |
|---|---|
| `--pdf FILE...` | print PDFs: page size (trim plus bleed), TrimBox where the file declares one, embedded images (ppi; the exact pixel size when each page is one picture), colour, PDF version, file size, page count |
| `--images FILE...` | interior page or spread images: pixel size at the printed size, colour mode, bit depth, ICC profile, density tag, file size, page count |
| `--covers FILE...` | cover side images against the printer's cover file size |
| `--layout FILE` | text placement, for the safe-area check (format below) |
| `--ppi N` | the resolution you export at; default the printer's recommended or minimum ppi, required when it publishes neither |
| `--pages N` | the book's page count (a spread is two pages): compared with a PDF's, or used for images |
| `--pdf-backend` | `auto` (poppler when installed), `poppler` or `scan` |
| `--specs DIR` | another folder of spec files; a file with the same key replaces a bundled one |
| `--json`, `--out FILE` | JSON instead of Markdown; write the report to a file |

Exit codes: 0 no check failed (warnings allowed), 1 a check failed, 2 the check could not run (unknown printer, missing
file, a malformed spec or layout, a value the printer does not publish and you did not give, poppler asked for and not
installed, or a bug, whose traceback is printed).

PDFs: with poppler, each image's ppi is measured where it is placed, so a laid-out page of several photos is checked
photo by photo. The byte scan reads page boxes and image headers without rendering: it knows where an image sits only
when each page holds exactly one, and otherwise says it cannot check the ppi.

## Printer specs

One JSON file per product in `src/photobook_preflight/printers/`. Each value is
`{"v": value, "src": "...", "status": "...", "note": "...", "rule": "..."}` (`note` and `rule` optional):

| Status | Meaning |
|---|---|
| `vendor` | stated on the vendor page in `src`, as of the spec's `checked` date |
| `derived` | worked out from vendor values; `src` starts `derived:` and shows how |
| `conflicting` | the vendor's own pages disagree; `v` is the product page's value and `note` gives the other |
| `unverified` | not readable on the vendor's pages (a search excerpt, a page that would not load, a table only the vendor's templates show); `note` says where it came from |
| `unknown` | not published; `v` is null |

A check that uses an `unverified` or `conflicting` value adds a warning naming it. `"rule": "recommended"` marks a value
the vendor recommends rather than requires: a file that differs gets a warning, not a failure. Lengths are `<name>_in`
or `<name>_mm`, in the vendor's own unit; file limits are in bytes. Fields the checks read: `unit` (`page` or
`spread`), `trim`, `bleed`, `safe`, `fold_safe`, `cover_side`, `ppi_recommended`, `ppi_min`, `pages_min`, `pages_max`,
`pages_multiple`, `colour_space`, `bit_depth`, `icc_embedded`, `pdf_version_min`, `max_pdf_bytes`, `max_file_bytes`.
Every spec is validated when it is loaded. A spec holds what the printer publishes, never a choice made for one book.

Bundled, checked 2026-12-07:

| Key | Alias | Product | Not settled on the vendor's pages |
|---|---|---|---|
| `prestophoto-seamless-layflat-12x12` | `presto12` | PrestoPhoto 12x12 Seamless Layflat | safe margin: 0.25 in on the product page, 3/4 in for important elements on the general PDF page; sRGB and PDF 1.5 or later are recommendations |
| `prestophoto-seamless-layflat-10x10` | `presto10` | PrestoPhoto 10x10 Seamless Layflat | the same |
| `saal-professional-line-12x12` | `saal12` | Saal Digital Professional Line 12 x 12 in (US store) | bleed (2 mm, unverified); resolution not published |
| `saal-professional-line-30x30` | `saal30` | Saal Digital Professional Line 30 x 30 cm (European stores) | the same |

To add a printer, write a spec file from the vendor's pages, run `python -m unittest discover -s tests` (it validates
every bundled spec), and open a pull request; or keep it in your own folder and pass `--specs DIR`.

## Layout format

The safe-area check reads where the text sits, in inches from the top left of the trimmed page or spread:

```json
{"unit": "spread", "size_in": [24, 12], "print_scale": 1.0,
 "pages": [{"id": "s01", "kind": "interior", "blocks": [{"x": 1.0, "y": 0.8, "w": 6.5, "h": 2.0}]},
           {"id": "cover", "kind": "cover", "blocks": []}]}
```

`print_scale` is the printed size over the laid-out size (for example 0.984 for a 12 in layout printed at 30 cm); the
layout's size times `print_scale` must match the printer's page or spread. On a spread, distance to the middle is checked against the printer's fold margin when it publishes one; on a cover the
middle is the spine and the trim margin applies.

## Develop

```sh
make verify          # the tests, the fixture check and a compile, as CI runs them
```

The test files in `tests/fixtures/` are invented: `make_fixtures.py` writes all of them (image headers with chosen
sizes and tags, small PDFs, sample poppler output), and CI checks that the committed files match its output.

## License

Copyright (C) 2026 Caleb Piekstra. Licensed under the GNU Affero General Public License, version 3 only
(AGPL-3.0-only); see LICENSE.
