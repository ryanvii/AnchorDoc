"""Presentation configuration does not participate in PDF detection or extraction."""

import re

from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.shared import Pt
from lxml import etree as E

w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def apply(doc, profile):
    root = doc._element.body
    family = "微软雅黑" if profile == "sans" else "宋体"
    latin = {"sans": "Cambria", "song-compact": "宋体"}.get(profile, "Times New Roman")
    body = 24 if profile == "song-large" else 21
    doc.settings.element.find(w + "themeFontLang").set(w + "eastAsia", "zh-CN")
    for s in doc.styles.element.iter(w + "style"):
        if s.get(w + "styleId", "").startswith("Heading"):
            for color in s.iter(w + "color"):
                color.attrib.clear()
                color.set(w + "val", "000000")
    for run in root.iter(w + "r"):
        if not any(t.text for t in run.iter(w + "t")):
            continue
        pr = run.get_or_add_rPr()
        cell = next(run.iterancestors(w + "tc"), None)
        p = next(run.iterancestors(w + "p"), None)
        sty = p.find(w + "pPr/" + w + "pStyle")
        heading = sty is not None and sty.get(w + "val", "").startswith("Heading")
        fonts = pr.get_or_add_rFonts()
        for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme"):
            fonts.attrib.pop(w + a, None)
        fonts.set(w + "eastAsia", family)
        if profile == "sans":
            E.SubElement(pr, w + "lang").set(w + "eastAsia", "zh-CN")
        font = latin
        if cell is not None and profile not in ("sans", "song-latin"):
            font = "宋体"
        if profile == "song-compact" and any("@" in t.text for t in p.iter(w + "t") if t.text):
            font = "Arial"
        fonts.set(w + "ascii", font)
        fonts.set(w + "hAnsi", font)
        old = pr.find(w + "sz")
        size = int(old.get(w + "val")) if old is not None else None
        if cell is not None:
            width = cell.find(w + "tcPr/" + w + "tcW")
            narrow = width is not None and width.get(w + "type") == "dxa" and int(width.get(w + "w")) < 650
            size = body if not narrow else min(body, max(16, size or body))
        elif heading:
            continue
        elif size is None or 20 <= size <= 22 and profile != "song-large":
            size = body
        if size:
            pr.get_or_add_sz().set(w + "val", str(size))


def toc_entry(p, block, doc):
    # Right align the original page label, including any original broken bookmarks.
    text = block["text"]
    m = re.fullmatch(r"(.+?)[.．·…]{4,}\s*(\d{1,4}|错误[！!]未定义书签。)", text)
    if not m:
        return False
    key, folio = m.groups()
    fmt = p.paragraph_format
    section = doc.sections[-1]
    usable = section.page_width - section.left_margin - section.right_margin
    fmt.tab_stops.add_tab_stop(usable - 15000, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    fmt.space_after = Pt(1)
    fmt.space_before = Pt(0)
    fmt.line_spacing = Pt(15)
    fmt.keep_together = True
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.add_run(key.rstrip())
    p.add_run().add_tab()
    p.add_run(folio)
    return True


def annotation(p, block):
    caption = block["layout"] == "caption"
    if caption:
        from docx.shared import RGBColor

        p.style = "Caption"
        for run in p.runs:
            run.font.color.rgb = RGBColor.from_string("263548")
            run.bold = bool(run.bold)
            run.italic = bool(run.italic)
    p.alignment = (
        WD_ALIGN_PARAGRAPH.CENTER if caption and len(block["text"]) < 72 else WD_ALIGN_PARAGRAPH.LEFT
    )
    fmt = p.paragraph_format
    fmt.keep_together = True
    fmt.keep_with_next = False
    fmt.space_before = Pt(0 if caption else 4)
    fmt.space_after = Pt(8)
    fmt.line_spacing = 1.1
    for run in p.runs:
        run.font.size = Pt(9 if caption else 8)


def numeric_grid(element, table):
    """Use compact numeric cells for wide or dense statement tables."""
    if table.ncols < 6 and table.nrows < 32:
        return
    half_points = 16 if table.ncols >= 8 else 17 if table.ncols >= 6 else 18
    for size in element.iter(w + "sz"):
        size.set(w + "val", str(half_points))
    for size in element.iter(w + "szCs"):
        size.set(w + "val", str(half_points))
    for margin in element.iter(w + "tblCellMar"):
        for side in margin:
            side.set(w + "w", "36" if side.tag in (w + "left", w + "right") else "15")
