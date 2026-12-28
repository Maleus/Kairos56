#!/usr/bin/env python3
"""Rebuild static/TeamApplication.pdf from the base form and the site data.

The paper application is the official three-page Kairos Inside form. Two
things on it are chapter-specific and change every weekend:

  * page 2 — the "Return Completed Application to" box (leader contact)
  * page 3 — the Team Schedule table under the Statement of Faith

This script takes the base form and rewrites only those two areas, reading
the values from the same data files that drive the website:

  data/schedule.yaml   -> the Team Schedule rows
  data/chapter.yaml    -> event dates, contact name / email / phone

Everything else on the form (all of page 1, the agreement, the Statement of
Faith and its SIGNATURE / DATE lines) is left exactly as it is in the base.

Usage (from the repo root):

    pip install pymupdf pyyaml
    python scripts/build_application_pdf.py

For a different leader's mailing address:

    python scripts/build_application_pdf.py \\
        --address "123 Main St." "Memphis, TN. 38101"

After regenerating, upload the same PDF to the DocuSeal template so the
online-signing copy matches the download.
"""

import argparse
import re
import sys
from pathlib import Path

import pymupdf
import yaml

ROOT = Path(__file__).resolve().parent.parent
BLACK, WHITE = (0, 0, 0), (1, 1, 1)

# Carlito is metric-compatible with Calibri, which the form is set in.
FONT_DIRS = [
    "/usr/share/fonts/truetype/crosextra",
    "/usr/share/fonts/carlito",
    "/usr/share/fonts/google-carlito-fonts",
    "~/Library/Fonts",
    "/Library/Fonts",
    "C:/Windows/Fonts",
]


def pick_fonts(font_dir):
    """Return {style: (fontname, fontfile)}; falls back to built-in Helvetica."""
    for d in ([font_dir] if font_dir else []) + FONT_DIRS:
        d = Path(d).expanduser()
        files = {
            "reg": d / "Carlito-Regular.ttf",
            "bold": d / "Carlito-Bold.ttf",
            "bi": d / "Carlito-BoldItalic.ttf",
        }
        if all(f.exists() for f in files.values()):
            return {
                "reg": ("carlito", str(files["reg"])),
                "bold": ("carlito-b", str(files["bold"])),
                "bi": ("carlito-bi", str(files["bi"])),
            }
    print("note: Carlito fonts not found; using built-in Helvetica "
          "(pass --font-dir to point at Carlito-*.ttf)", file=sys.stderr)
    return {"reg": ("helv", None), "bold": ("hebo", None), "bi": ("hebi", None)}


def put(page, point, text, font, size):
    name, file = font
    if file is None:                 # built-in Helvetica has no en/em dash
        text = text.replace("—", "-").replace("–", "-")
    page.insert_text(point, text, fontname=name, fontfile=file, fontsize=size, color=BLACK)


def spans(page):
    for block in page.get_text("dict")["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                if span["text"].strip():
                    yield span


def squash(text):
    """Compare text ignoring whitespace (the form splits words across spans)."""
    return re.sub(r"\s+", "", text)


def plain(text):
    """Strip the Markdown the website uses, and a trailing '!', for print."""
    text = re.sub(r"\*\*|__|\*", "", str(text or "")).strip()
    return text[:-1].rstrip() if text.endswith("!") else text


def white_box_under(page, label):
    """The white text box that sits under a label inside a yellow panel."""
    anchors = [s for s in spans(page) if s["text"].strip().startswith(label)]
    if len(anchors) != 1:
        sys.exit(f"error: expected one '{label}' label on page {page.number + 1}, "
                 f"found {len(anchors)}")
    a = pymupdf.Rect(anchors[0]["bbox"])
    boxes = [
        g["rect"] for g in page.get_drawings()
        if g.get("fill") == WHITE and g["rect"].y0 >= a.y1 - 2 and g["rect"].y0 - a.y1 < 40
        and g["rect"].x0 < a.x1 and g["rect"].x1 > a.x0
    ]
    if not boxes:
        sys.exit(f"error: no text box found under '{label}'")
    return min(boxes, key=lambda r: r.y0)


def lines_in(page, box):
    """Text lines inside a box: [(baseline_y, [spans left-to-right])]."""
    rows = {}
    for s in spans(page):
        r = pymupdf.Rect(s["bbox"])
        cx, cy = (r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2
        if box.x0 <= cx <= box.x1 and box.y0 <= cy <= box.y1:
            rows.setdefault(round(s["origin"][1], 1), []).append(s)
    return [(y, sorted(v, key=lambda s: s["bbox"][0])) for y, v in sorted(rows.items())]


def rewrite_lines(page, box, wanted, font, size=11):
    """Replace each line in `box` whose text differs from `wanted` (same order)."""
    existing = lines_in(page, box)
    if len(existing) != len(wanted):
        sys.exit(f"error: page {page.number + 1} box has {len(existing)} text lines, "
                 f"expected {len(wanted)} — is this the right base form?")
    todo = []
    for (_, line_spans), text in zip(existing, wanted):
        current = "".join(s["text"] for s in line_spans)
        if text is None or squash(current) == squash(text):
            continue
        rect = pymupdf.Rect(line_spans[0]["bbox"])
        for s in line_spans[1:]:
            rect |= pymupdf.Rect(s["bbox"])
        page.add_redact_annot(rect + (-0.5, 0, 0.5, 0), fill=WHITE)
        todo.append((pymupdf.Point(line_spans[0]["origin"]), text, current.strip()))
    if todo:
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        for origin, text, was in todo:
            put(page, origin, text, font, size)
            print(f"  page {page.number + 1}: '{was}' -> '{text}'")


def build(args):
    chapter = yaml.safe_load(Path(args.chapter).read_text(encoding="utf-8"))
    schedule = yaml.safe_load(Path(args.schedule).read_text(encoding="utf-8"))
    event = chapter.get("event", {})
    contact = chapter.get("contact", {})
    fonts = pick_fonts(args.font_dir)

    # Schedule rows; the row naming the event itself becomes the big last row.
    event_name = str(event.get("name", "")).lower()
    rows = []
    for m in schedule.get("meetings", []):
        note = plain(m.get("notes"))
        if event_name and event_name in note.lower():
            continue
        rows.append((str(m.get("number", "")).strip(), plain(m.get("date")), note))
    if not rows:
        sys.exit("error: no meetings found in the schedule file")
    dates = re.sub(r",?\s*\d{4}\s*$", "", str(event.get("dates", "")))
    dates = re.sub(r"\s*[–-]\s*", " – ", dates)
    weekend = (dates, str(event.get("event_type", "weekend")).title())

    doc = pymupdf.open(args.base)
    if len(doc) != 3:
        sys.exit(f"error: base form has {len(doc)} pages, expected 3")

    # ---- page 2: return box + "see below" pointer ----
    p2 = doc[1]
    street, city = args.address if args.address else (None, None)
    return_box = white_box_under(p2, "Return Completed Application to")
    base_name = "".join(s["text"] for s in lines_in(p2, return_box)[0][1])
    if contact.get("name") and squash(contact["name"]) != squash(base_name) and not args.address:
        print(f"WARNING: contact name is '{contact['name']}' but the mailing address is "
              f"still the base form's ({base_name.strip()}'s). Pass --address to replace it.",
              file=sys.stderr)
    rewrite_lines(p2, return_box, [
        contact.get("name") or None,
        street,
        city,
        f"Email: {contact['email']}" if contact.get("email") else None,
        f"Cell: {contact['phone']}" if contact.get("phone") else None,
    ], fonts["reg"])
    rewrite_lines(p2, white_box_under(p2, "Team Schedule Information"), ["See Below"], fonts["reg"])

    # ---- page 3: replace the schedule table ----
    p3 = doc[2]
    heading = [s for s in spans(p3) if s["text"].strip() == "Team Schedule"]
    if len(heading) != 1:
        sys.exit("error: 'Team Schedule' heading not found on page 3 of the base form")
    heading_bottom = heading[0]["bbox"][3]
    old = [g["rect"] for g in p3.get_drawings() if g["rect"].y0 > heading_bottom]
    if not old:
        sys.exit("error: no schedule table found under the 'Team Schedule' heading")
    top = min(r.y0 for r in old)
    bottom_old = max(r.y1 for r in old)
    p3.add_redact_annot(pymupdf.Rect(44, top - 1.5, 536, bottom_old + 3), fill=WHITE)
    p3.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)

    x0, x1 = 53.0, 525.0            # table edges
    col_date, col_note = 95.8, 242.4
    strip, big_h, limit = 14.0, 34.5, 748.0
    row_h = min(29.5, (limit - top - strip - big_h) / len(rows))
    if row_h < 16:
        sys.exit(f"error: {len(rows)} schedule rows will not fit on page 3")
    size = 12 if row_h >= 22 else 10.5

    y = top + strip
    grid = [y]
    for number, date, note in rows:
        base = y + row_h * 0.61
        put(p3, (60.8, base), number, fonts["bi"], size)
        put(p3, (col_date, base), date, fonts["bi"], size)
        if note:
            put(p3, (col_note + 2.7, base), note, fonts["bi"], size)
        y += row_h
        grid.append(y)
    put(p3, (56.5, y + 24.0), weekend[0], fonts["bold"], 20)
    put(p3, (col_note, y + 24.0), weekend[1], fonts["bold"], 20)
    bottom = y + big_h

    shape = p3.new_shape()
    shape.draw_rect(pymupdf.Rect(x0, top, x1, bottom))
    for gy in grid:
        shape.draw_line((x0, gy), (x1, gy))
    shape.finish(color=BLACK, width=0.6, fill=None)
    shape.commit()
    print(f"  page 3: {len(rows)} schedule rows + '{weekend[0]} {weekend[1]}'")

    doc.subset_fonts()
    doc.save(args.out, garbage=4, deflate=True)
    print(f"wrote {args.out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", default=ROOT / "scripts" / "TeamApplication-base.pdf",
                    help="the base three-page form (default: scripts/TeamApplication-base.pdf)")
    ap.add_argument("--schedule", default=ROOT / "data" / "schedule.yaml")
    ap.add_argument("--chapter", default=ROOT / "data" / "chapter.yaml")
    ap.add_argument("--out", default=ROOT / "static" / "TeamApplication.pdf")
    ap.add_argument("--address", nargs=2, metavar=("STREET", "CITY_STATE_ZIP"),
                    help="replace the two mailing-address lines in the return box")
    ap.add_argument("--font-dir", help="folder holding Carlito-Regular/Bold/BoldItalic.ttf")
    build(ap.parse_args())


if __name__ == "__main__":
    main()
