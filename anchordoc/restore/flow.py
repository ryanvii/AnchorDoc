"""Recover wrapped prose from PDF line runs while retaining independent form fields."""

import re


def boundary(a, b):
    s, t = (re.sub(r"\s+", "", x.text) for x in (a, b))
    em = max(a.avg_size, b.avg_size, 1)
    if not s or not t or a.page <= 1 or abs(a.avg_size - b.avg_size) > max(1.25, 0.16 * em):
        return False
    if b.page == a.page:
        if not -4 <= b.y0 - a.y1 <= 1.55 * em or b.y0 - a.y0 < 0.65 * em:
            return False
    elif b.page != a.page + 1 or b.y0 > b.page_h * 0.17:
        return False
    elif a.y1 < a.page_h * 0.77:
        if not (s.endswith("、") and s.count("（") > s.count("）") and "）" in t and b.x0 <= a.x0):
            return False
        return True
    if re.search(r"(?:章|签字|签章)[）)]$", s):
        return False
    if (
        len(s) >= 23
        and a.x1 > 0.75 * a.page_w
        and a.x0 - b.x0 > 1.4 * em
        and t.endswith("。")
        and not re.search("[：:]", t)
        and b.x0 < a.page_w * 0.15
    ):
        return True
    if (
        len(s) >= 17
        and a.x1 > 0.78 * a.page_w
        and s.endswith("、")
        and s.count("“") > s.count("”")
        and "”" in t
    ):
        return True
    if (
        a.x1 > 0.88 * a.page_w
        and re.search(r"：.{1,5}$", s)
        and re.search(r"：\s{5,}[^\s]{1,5}$", a.text.strip())
        and abs(a.x0 - b.x0) < 3
        and not re.search("[：:]", t)
    ):
        return True
    if re.search("[A-Z]{3,}$", s) and re.match(r"^（[A-Z0-9/.-]+）", t) and abs(a.x0 - b.x0) < 3:
        return True
    if (
        len(s) < 15
        or a.x1 < 0.80 * a.page_w
        or a.x1 - a.x0 < 0.55 * a.page_w
        or a.x0 > 0.28 * a.page_w
        or b.x0 > 0.28 * b.page_w
    ):
        return False
    if not -4.25 * em <= b.x0 - a.x0 <= 3.8 * em:
        return False
    if s.endswith(tuple("。；？！?!：:;_＿。”；”")) or re.search(
        r"[.．·…]{3}|(?:签字|盖章|公章|签章)[）)]?$", s
    ):
        return False
    if re.search(
        r"[.．·…]{3}|^[章附表图注致说明]{1,3}[：:]|^[一二三四五六七八九十]+、|^[①-⑳]|^第.{1,5}[章篇节]|^\d+[、．.]\D",
        t,
    ):
        return False
    if re.match(
        r"^(?:[（(][A-Za-z一二三四五六七八九十\d]{1,3}[）)]|\d+\.\d+|第.{1,4}条)", t
    ) and not re.search(r"第$|条款$|\d+\.\d+(?:\.\d+)?$|[和与、至及]$", s):
        return False
    if re.match(r"^[^\W\d_][\w ]{0,14}[：:]", t):
        return False
    if re.match(r"^(?:[_＿]*年[_＿]*月|[_＿]{3,}[（(]|（小写）|其中：|附件[一二三四五六七八九十\d])", t):
        return False
    # A rightward shift generally begins a new paragraph. Lists with hanging
    # indents and references are exceptions when a full line wraps.
    if b.x0 > a.x0 + 0.7 * em and (
        a.x1 < 0.835 * a.page_w
        or b.x0 < 0.15 * b.page_w
        and not re.match(r"^(?:注|说明|[（(]|\d|[一二三四五六七八九十])", s)
    ):
        return False
    return True


def join_overlays(items, audit):
    # Some exporters draw the punctuation in a separate PDF text object.
    # Only interleave a punctuation-only row if all spans occupy distinct slots.
    out = []
    for k, b in items:
        if k == "line" and out and out[-1][0] == "line":
            a = out[-1][1]
            if (
                a.page == b.page
                and abs(a.y1 - b.y1) < 2
                and a.x0 < b.x0 < b.x1 < a.x1
                and re.fullmatch(r"(?:（\s*）\s*、\s*){2,}", b.text.strip())
            ):
                parts = sorted([s for s in a.spans + b.spans if s.text.strip()], key=lambda v: v.x0)
                if all(line.x1 <= r.x0 + 1 for line, r in zip(parts, parts[1:])):
                    audit.append(dict(kind="line_overlay", page=b.page, before=[a.text, b.text]))
                    a.spans = parts
                    continue
        out.append((k, b))
    items[:] = out


def title_tail(a, b):
    if a.page != b.page or b.y0 - a.y1 > 1.7 * a.avg_size or b.y0 - a.y0 < 0.35 * a.avg_size:
        return False
    if (
        a.page == 1
        and a.y0 < a.page_h * 0.2
        and a.is_bold
        and b.is_bold
        and a.avg_size >= 14
        and abs(a.avg_size - b.avg_size) < 0.6
        and abs(a.x0 + a.x1 - a.page_w) < 24
        and abs(b.x0 + b.x1 - b.page_w) < 24
    ):
        return True
    if (
        a.x1 < 0.82 * a.page_w
        or a.x0 > 0.24 * a.page_w
        or abs(b.x0 + b.x1 - b.page_w) > 25
        or abs(a.avg_size - b.avg_size) > 1.2
    ):
        return False
    s, t = (re.sub(r"\s+", "", line.text) for line in (a, b))
    return (
        len(s) >= 14
        and len(t) <= 12
        and any(s.count(a) > s.count(b) and t.endswith(b) for a, b in [("（", "）"), ("(", ")")])
    )


def column_wrap(a, b):
    """Wrap prose only within the same detected column and text band."""
    band = getattr(a, "_column_band", None)
    if band is None or band is not getattr(b, "_column_band", None):
        return False
    em = max(a.avg_size, b.avg_size, 1)
    if abs(a.avg_size - b.avg_size) > em * 0.09 or not -0.45 * em <= a.x0 - b.x0 <= em * 1.55:
        return False
    if not 0.72 * em < b.y0 - a.y0 < 1.55 * em or a.x1 - a.x0 < a.page_w * 0.25:
        return False
    if a.text.strip().endswith(("。", "；", ":", "：", "?", "!")):
        return False
    return bool(re.match(r"[a-zA-Z0-9(§]", b.text.lstrip()) and len(a.text.strip()) >= 25)


def tag(items, toc):
    for (k, a), (j, b) in zip(items, items[1:]):
        if k != j or k != "line" or a.page in toc or b.page in toc:
            continue
        if title_tail(a, b):
            b._title_tail = a
            a._title = True
        elif column_wrap(a, b) or boundary(a, b):
            a._wraps = True
            b._continuation = a


def format_body(p, b):
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    ls = b["lines"]
    if b.get("balanced_title"):
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_together = True
        p.paragraph_format.keep_with_next = True
        return
    if b["level"] or b["zone"] == "toc" or not ls:
        return
    f = p.paragraph_format
    if b.get("reflow"):
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        f.widow_control = True
        if len(b["text"]) <= 180:
            f.keep_together = True
        f.space_after = Pt(3)
        offset = ls[0]["x0"] - ls[1]["x0"]
        if 1.35 <= offset / max(1, ls[0]["avg_size"]) <= 3.35:
            f.first_line_indent = Pt(round(offset, 1))
    if re.match(r"^（[A-Z]）", b["text"]):
        f.first_line_indent = Pt(21)
    if (
        b["centered"]
        and len(ls) == 1
        and len(b["text"]) < 27
        and 13 <= ls[0]["avg_size"] <= 16
        and not re.search(r"[：:。_]", b["text"])
    ):
        for r in p.runs:
            r.font.size = Pt(round(ls[0]["avg_size"] * 2) / 2)
        f.keep_with_next = True


def column_gutter(lines, width):
    """Look for two prose columns sharing a persistent empty central band."""
    body = [line for line in lines if len(line.text.strip()) >= 20 and line.x1 - line.x0 > width * 0.2]
    if len(body) < 12:
        return None
    mid = width / 2
    left = [line for line in body if line.x1 <= mid - 2]
    right = [line for line in body if line.x0 >= mid + 2]
    if min(len(left), len(right)) < 5 or len(left) + len(right) < len(body) * 0.72:
        return None
    overlap = min(max(line.y1 for line in side) for side in (left, right)) - max(
        min(line.y0 for line in side) for side in (left, right)
    )
    return mid if overlap > body[0].page_h * 0.14 else None


def dynamic_gutters(lines, width):
    """Adapted from pdf2docx-healer flow_layout._gutters and _parallel.

    Sweep line edges; independent vertical overlap and aligned starts stop
    accidental whitespace in short lines becoming a column boundary.
    """
    from statistics import median

    body = [
        line
        for line in lines
        if len(line.text.strip()) >= 14
        and line.x1 - line.x0 >= width * 0.14
        and sum(c.isalpha() for c in line.text) >= 8
    ]
    if len(body) < 10:
        return ()
    em = median(line.avg_size for line in body)
    events = sorted((x, delta) for line in body for x, delta in ((line.x0, 1), (line.x1, -1)))
    gaps = []
    start = events[0][0]
    count = 0
    threshold = max(1, int(0.15 * len(body)))
    for x, delta in events:
        before = count
        count += delta
        if before > threshold >= count:
            start = x
        elif before <= threshold < count and x - start >= max(6, 0.65 * em):
            mid = (x + start) / 2
            if width * 0.17 < mid < width * 0.83:
                gaps.append(mid)
    valid = []
    for mid in gaps:
        left = [a for a in body if a.x1 <= mid]
        right = [a for a in body if a.x0 >= mid]
        if min(len(left), len(right)) < 4:
            continue
        bands = [(min(a.y0 for a in side), max(a.y1 for a in side)) for side in (left, right)]
        overlap = min(b for _, b in bands) - max(t for t, _ in bands)
        if overlap < max(4 * em, 0.3 * min(b - t for t, b in bands)):
            continue
        valid.append(mid)
    if len(valid) > 2:
        return ()
    bounds = [0, *valid, width]
    for lo, hi in zip(bounds, bounds[1:]):
        part = [a for a in body if a.x0 >= lo and a.x1 <= hi]
        if len(part) < 4 or median(a.x1 - a.x0 for a in part) < (hi - lo) * 0.43:
            return ()
    return tuple(valid)


def reading_order(items, gutters, *, start=0, stops=()):
    """Flush the current band at spanning objects. Preserve each column's order."""
    from bisect import bisect_right

    if isinstance(gutters, (int, float)):
        gutters = (gutters,)
    out = []
    columns = [[] for _ in range(len(gutters) + 1)]

    def flush():
        for column in columns:
            out.extend(column)
            column.clear()

    bands = [object() for _ in columns]
    for item in items:
        if item[0] < start:
            out.append(item)
            continue
        obj = item[3]
        x, r = (obj.x0, obj.x1) if item[2] == "line" else (obj.bbox[0], obj.bbox[2])
        spanning = any(x < g < r for g in gutters)
        if spanning or (stops and item[0] > stops[0]):
            flush()
            bands = [object() for _ in columns]
            stops = [y for y in stops if y >= item[0]]
        if spanning:
            out.append(item)
            continue
        idx = bisect_right(gutters, x)
        if item[2] == "line":
            obj._column_band = bands[idx]
        columns[idx].append(item)
    flush()
    return out


def repair_words(items, audit):
    """Adapted from docx_healer.flow_text.join_decision, with stricter evidence."""
    vocab = {
        word.lower()
        for k, line in items
        if k == "line"
        for word in re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", line.text)
    }
    for (k, left), (j, right) in zip(items, items[1:]):
        if k != "line" or j != "line" or left.page != right.page:
            continue
        if getattr(right, "_continuation", None) is not left:
            continue
        tail = re.search(r"(?<![A-Za-z-])([a-zA-Z]{3,})([-\u00ad])$", left.text)
        head = re.match(r"[a-z]+", right.text)
        if not tail or not head:
            continue
        a, b = tail[1].lower(), head[0]
        if a + "-" + b in vocab or (tail[2] == "-" and a + b not in vocab):
            continue
        right._join_word = True
        audit.append(dict(kind="line_hyphen", page=left.page, before=[tail[0], b], after=tail[1] + b))


def has_unruled_grid(lines):
    """Flag aligned numeric runs left outside any recognized table.

    Do not invent cells or move values without reliable column boundaries.
    """
    rows = {}
    for line in lines:
        if not re.fullmatch(r"\s*[(+−-]?\d[\d, .]*%?\)?\s*", line.text):
            continue
        # Cluster right edges in PDF points. Use the original line fragments
        # before same-baseline merging could erase distinct numeric columns.
        rows.setdefault(round(line.y1 / 3), set()).add(round(line.x1 / 5))
    counts = {}
    for xs in rows.values():
        if len(xs) >= 2:
            for x in xs:
                counts[x] = counts.get(x, 0) + 1
    return sum(count >= 4 for count in counts.values()) >= 2


def local_gutter(lines, width, regions):
    """Use short paired columns immediately beside or below an anchored figure."""
    mid = width / 2
    for box, cap in regions:
        if box[0] >= mid or box[2] <= mid:
            if (
                sum(
                    box[1] < line.y0 < cap[3]
                    and (line.x1 <= mid if box[0] >= mid else line.x0 >= mid)
                    and len(line.text.strip()) >= 18
                    for line in lines
                )
                >= 3
            ):
                return mid
        below = [
            line
            for line in lines
            if cap[3] < line.y0 < cap[3] + 95
            and line.x1 - line.x0 > width * 0.29
            and len(line.text.strip()) >= 24
        ]
        left = [line for line in below if line.x1 <= mid - 2]
        right = [line for line in below if line.x0 >= mid + 2]
        if len(left) + len(right) >= 3 and any(abs(a.y0 - b.y0) < 3 for a in left for b in right):
            return mid
    return None


def front_matter_end(lines, width):
    """Keep paired author/contact lines together ahead of the first prose columns."""
    if not lines or lines[0].page != 1:
        return 0
    # Paired contact addresses are a strong signal. Width alone can
    # mistake the second line of a long paper title for column text.
    contacts = [line for line in lines if "@" in line.text and line.y0 < line.page_h * 0.32]
    return max(
        (
            max(a.y1, b.y1)
            for a in contacts
            for b in contacts
            if a.x1 <= width / 2 <= b.x0 and abs(a.y0 - b.y0) < 4
        ),
        default=0,
    )


# Based on flow_lists.parse_marker from pdf2docx-healer. Literal markers
# survive editing and keep their source offsets (no implicit renumbering).
_MARKER = re.compile(r"^(?:[•▪◦●]|\(\d{1,3}\)|\d{1,3}[.)]|[A-Za-z][.)])\s+\S")


def mark_lists(items):
    for kind, line in items:
        if kind == "line" and _MARKER.match(line.text.lstrip()):
            line._item = True
            if hasattr(line, "_continuation"):
                del line._continuation
