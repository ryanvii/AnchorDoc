"""Recover anchored figures without turning entire pages into pictures."""

import re
from math import floor

_CAPTION = re.compile(
    r"^(?:fig(?:ure)?\.?\s*\d+|图\s*\d+(?:[-.]\d+)*)(?:\s*[:：.]|\s*$|(?<=\d)\s+(?=[\u4e00-\u9fff]))",
    re.I,
)


def contains(box, rect):
    x, y, r, b = rect
    return box[0] <= (x + r) / 2 <= box[2] and box[1] <= (y + b) / 2 <= box[3]


def _band(cap, lines, width):
    """Avoid the neighbouring column, including alongside short centred labels."""
    x, y, r, _ = cap
    mid = width / 2
    if x < mid < r:
        return 0, width
    other = [(a, c) for a, t, c, d in lines if y - 100 < d and t < y + 10 and c - a > width * 0.16]
    if r <= mid and any(a >= mid for a, c in other):
        return 0, mid
    if x >= mid and any(c <= mid for a, c in other):
        return mid, width
    return 0, width


def _ink_bounds(ink, left, right, bottom, limit, gap):
    """Trace contiguous visible ink upward. PDF clip paths often cover the whole page."""
    start, r = int(left), int(right)
    top = end = None
    for row in range(floor(bottom) - 1, max(-1, int(limit) - 1), -1):
        if ink.crop((start, row, r, row + 1)).getbbox():
            if end is None:
                end = row + 1
            top = row
        elif (top or bottom) - row > (gap if top is not None else 28):
            break
    if top is None or end - top < 30:
        return None
    a, _, c, _ = ink.crop((start, top, r, end)).getbbox()
    return max(left, start + a - 2), max(limit, top - 2), min(right, start + c + 2), min(bottom, end + 2)


def regions(page, raw, drawings):
    """Return (clip, first caption line) pairs only with corroborating graphics."""
    lines = [
        (line["bbox"], "".join(s["text"] for s in line["spans"]).strip())
        for block in raw["blocks"]
        for line in block.get("lines", ())
        if line["dir"][0] > 0.95
    ]
    captions = sorted((box for box, text in lines if _CAPTION.match(text)), key=lambda box: box[1])
    w, h = page.rect.width, page.rect.height
    if not captions or page.rotation or max(w, h) > 4000 or len(captions) > 16:
        return []
    import pymupdf
    from PIL import Image

    images = [i["bbox"] for i in page.get_image_info()]
    if not images and len(drawings) < 3:
        return []
    pix = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False, annots=False)
    ink = Image.frombytes("L", (pix.width, pix.height), pix.samples).point(lambda v: 255 if v < 241 else 0)
    found = []
    for cap in captions:
        left, right = _band(cap, [box for box, _ in lines], w)
        y = cap[1]
        limit = max([0] + [c[3] for c in captions if c[3] < y and left < c[2] and c[0] < right])
        # Respect a preceding full-width caption even for a narrow panel.
        for line, _ in sorted(lines, key=lambda item: item[0][1]):
            if limit and -2 <= line[1] - limit < 4 and line[0] < right and left < line[2] and line[3] < y:
                limit = max(limit, line[3] + 1)
        # A single large illustration often has white padding or a running
        # header just above it. Use its exact PDF placement in that case.
        candidates = [
            a
            for a in images
            if 0 <= y - a[3] <= 28
            and a[1] >= limit
            and a[2] - a[0] > 0.30 * w
            and 32 < a[3] - a[1] < 0.82 * h
            and a[0] >= left - 2
            and a[2] <= right + 2
            and a[0] < cap[2]
            and a[2] > cap[0]
        ]
        if len(candidates) == 1:
            a = candidates[0]
            if not any(
                a[1] < box[3]
                and box[1] < a[3]
                and left < box[2]
                and box[0] < right
                and not contains(a, box)
                for box in images + [b for b, _ in lines]
            ):
                found.append((a, cap))
                continue
        # Lines of consecutive prose above a plot must stay editable.
        prose = [
            b
            for b, t in lines
            if limit < b[3] < y
            and left <= b[0]
            and b[2] <= right
            and len(t) >= 28
            and b[2] - b[0] > 0.44 * (right - left)
        ]
        for b in prose:
            if any(0 < b[1] - a[1] < 20 and abs(b[0] - a[0]) < 10 for a in prose):
                limit = max(limit, b[3] + 1)
        # Include separated panels of a composite plot. A short final prose
        # line after the preceding paragraph is still part of that paragraph.
        if limit:
            for a, text in lines:
                if left <= a[0] and a[2] <= right and -2 <= a[1] - limit < 4 and len(text) > 4 and a[3] < y:
                    limit = max(limit, a[3] + 1)
        rect = _ink_bounds(ink, left, right, y, limit, 21 if right - left == w else 16)
        if not rect:
            continue
        x, t, r, b = rect
        if r - x < 45 or b - t > h * 0.82 or r < cap[0] or x > cap[2]:
            continue
        # A single word or last line of prose can be separated from the
        # image by less than the internal gap between stacked chart panels.
        panels = [a for a in images if contains(rect, a) and a[2] - a[0] > 30 and a[3] - a[1] > 30]
        if panels:
            panel_top = min(a[1] for a in panels)
            ends = [
                a[3]
                for a, text in lines
                if contains(rect, a)
                and a[3] < panel_top - 4
                and len(text) > 20
                and a[2] - a[0] > 0.28 * (right - left)
            ]
            if ends and panel_top - max(ends) < 24:
                rect = _ink_bounds(ink, left, right, y, max(ends) + 1, 21)
                if not rect:
                    continue
                x, t, r, b = rect
        raster = any(
            contains(rect, a)
            and a[2] - a[0] >= 24
            and a[3] - a[1] >= 24
            and a[1] >= t - 4
            and a[3] <= b + 4
            for a in images
        )
        paths = [
            d["rect"]
            for d in drawings
            if contains(rect, d["rect"]) and d["rect"][1] >= t - 3 and d["rect"][3] <= b + 3
        ]
        if not raster and (len(paths) < 3 or max(a[3] for a in paths) - min(a[1] for a in paths) < 20):
            continue
        # A real grid with ruling lines only should remain a native table.
        if not raster and all(a.width < 2 or a.height < 2 for a in paths):
            if (
                sum(a.width > 0.7 * (r - x) for a in paths) >= 3
                and sum(a.height > 0.7 * (b - t) for a in paths) >= 3
            ):
                continue
        # Text panels and listings should stay as editable text.
        if (
            not raster
            and len(paths) < 70
            and sum(contains(rect, a) and a[2] - a[0] > 120 and len(text) > 24 for a, text in lines) >= 6
        ):
            continue
        if any(
            contains(rect, a) and not any(d[1] <= a[1] + 2 and d[3] >= a[3] - 2 for d in paths)
            for a in prose
        ):
            continue
        found.append((rect, cap))
    return found


def group_caption(lines, cap):
    """Keep the caption attached across column ordering and paragraph reflow."""
    first = next(
        (line for line in lines if abs(line.y0 - cap[1]) < 3 and abs(line.x0 - cap[0]) < 4),
        None,
    )
    if first is None:
        return []
    group = [first]
    # Separate PDF objects on the same baseline can split the number
    # from its description, including across the page midpoint.
    if _CAPTION.fullmatch(first.text.strip()):
        for line in lines:
            if abs(line.y0 - first.y0) < 2 and 0 <= line.x0 - first.x1 < 16:
                group.append(line)
                break
    for line in lines:
        last = group[-1]
        if line.y0 <= last.y0 + 3 or abs(line.x0 - first.x0) > 5:
            continue
        if (
            line.y0 - last.y0 > first.avg_size * 1.45
            or abs(line.avg_size - first.avg_size) > 1.1
            or last.x1 < first.x1 - 12
            or line.x1 > first.x1 + 12
            or _CAPTION.match(line.text.strip())
        ):
            break
        group.append(line)
    return group
