"""Geometry-only recovery of clipped table bottoms and single-row continuations."""

import re


def ruled_tables(page, **options):
    """Reserve unruled text for the source-aware stream detector.

    With the layout extension installed, PyMuPDF can synthesize tables
    even when the caller requests strict lines. Older builds predate the
    layout keyword and only implement the geometry pass.
    """
    try:
        return page.find_tables(use_layout=False, **options)
    except TypeError as exc:
        if "unexpected keyword argument 'use_layout'" not in str(exc):
            raise
        return page.find_tables(**options)


def clipped_bottom(page, drawings, tables, audit):
    h, w = page.rect.height, page.rect.width
    # Never use filled rectangles as edges. Require a real off-sheet horizontal
    # rule and at least three long vertical strokes terminating on that rule.
    strokes = [
        d["rect"]
        for d in drawings
        if d.get("type") in ("s", "fs")
        and d.get("stroke_opacity", 1) > 0.1
        and d.get("color") != (1.0, 1.0, 1.0)
    ]
    for edge in strokes:
        if not (edge.height < 1.2 and edge.width > w * 0.2 and h < edge.y0 <= h + min(18, h * 0.03)):
            continue
        a, b = edge.x0, edge.x1
        cols = sorted(
            {
                round((r.x0 + r.x1) / 2, 1)
                for r in strokes
                if r.width < 1.2
                and abs(r.y1 - edge.y0) < 1.5
                and r.y0 < h - 18
                and a - 1.5 <= r.x0 <= b + 1.5
            }
        )
        if len(cols) < 3 or abs(cols[0] - a) > 2 or abs(cols[-1] - b) > 2:
            continue
        if not any(
            r.height < 1.2 and abs(r.x0 - a) < 2 and abs(r.x1 - b) < 2 and r.y0 < h - 18 for r in strokes
        ):
            continue
        retry = ruled_tables(
            page, horizontal_strategy="lines_strict", add_lines=[((a, h - 0.1), (b, h - 0.1))]
        )
        for alt in retry.tables:
            x, y, x2, y2 = alt.bbox
            if abs(x - a) > 2 or abs(x2 - b) > 2 or abs(y2 - h) > 2 or alt.row_count < 2:
                continue
            prior = [
                t
                for t in tables
                if abs(t.bbox[0] - x) < 2
                and abs(t.bbox[2] - x2) < 2
                and y - 2 <= t.bbox[1]
                and t.bbox[3] < h - 2
            ]
            if len(prior) > 1 or (prior and abs(prior[0].bbox[1] - y) > 2):
                continue
            if prior and (alt.col_count != prior[0].col_count or alt.row_count <= prior[0].row_count):
                continue
            if any(not any(abs(c - e) < 2 for cell in alt.cells for e in (cell[0], cell[2])) for c in cols):
                continue
            if prior:
                tables.remove(prior[0])
            tables.append(alt)
            audit.append(
                dict(
                    kind="clipped_bottom",
                    page=page.number + 1,
                    bbox=alt.bbox,
                    baseline=edge.y0,
                    columns=cols,
                )
            )
    return tables


def strip_folios(page, tab, mat, votes, audit):
    # Only standalone centered numbers on a confirmed consecutive folio run.
    h, w = page.rect.height, page.rect.width
    if tab.bbox[3] < 0.84 * h:
        return
    p = page.number + 1
    for x, y, r, b, s, *_ in page.get_text("blocks"):
        val = s.strip()
        if (
            y < h * 0.84
            or b - y >= 21
            or abs((x + r) / 2 - w / 2) >= 0.045 * w
            or not re.fullmatch(r"[1-9]\d{0,3}", val)
        ):
            continue
        seq = votes.get(p - int(val), set())
        if len(seq) < 5 or not any(
            all(q in seq for q in range(start, start + 3)) for start in range(p - 2, p + 1)
        ):
            continue
        for i, row in enumerate(tab.rows):
            for j, box in enumerate(row.cells):
                if not box or not (box[0] < (x + r) / 2 < box[2] and box[1] < (y + b) / 2 < box[3]):
                    continue
                lines = (mat[i][j] or "").splitlines()
                matches = [k for k, line in enumerate(lines) if line.strip() == val]
                if (
                    len(matches) == 1
                    and len(lines) > 1
                    and any(re.search("[\u3400-\u9fff]", line) for line in lines)
                ):
                    lines.pop(matches[0])
                    mat[i][j] = "\n".join(lines)
                    audit.append(
                        dict(kind="footer", rule="in_table_sequence", page=p, before=val, bbox=[x, y, r, b])
                    )


def single_tail(prev, tab, pno, mat, h):
    if not prev or prev.end_page != pno - 1 or tab.bbox[1] > 0.18 * h:
        return False
    if prev.last_bbox[3] < 0.77 * prev.page_h or tab.col_count != prev.ncols or prev.ncols < 2:
        return False
    if mat[0][0] or not any(mat[0][1:]):
        return False
    if not all(tab.rows[0].cells):
        return False
    edges = [rect[0] for rect in tab.rows[0].cells] + [tab.bbox[2]]
    if len(edges) != len(prev.col_edges) or max(abs(u - v) for u, v in zip(edges, prev.col_edges)) > 3:
        return False
    # Preserve previous row identity. Do not swallow an independent heading.
    for j, text in enumerate(mat[0]):
        if text and not any(
            c.c0 == j and c.r0 + c.rowspan == prev.nrows and c.text and c.colspan == 1 for c in prev.cells
        ):
            return False
    return True


def grid_header(tab, r):
    cells = sorted((c for c in tab.cells if c.r0 == r), key=lambda c: c.c0)
    return tuple((c.c0, c.colspan, "".join(c.text.split())) for c in cells)


def carry_spans(prev, nxt, start, audit):
    """Continue an unfinished value while extending vertical key cells.
    Repeated complete records and independent criteria must retain their own row."""
    if start >= nxt.nrows or abs(prev.col_edges[-1] - nxt.col_edges[-1]) > 4:
        return False
    first = [c for c in nxt.cells if c.r0 == start]
    filled = [c for c in first if c.text.strip()]
    spans = [c for c in first if c.rowspan > 1]
    if len(filled) != 1 or not spans or any(c.text.strip() or c.nested for c in spans):
        return False
    c = filled[0]
    if c.c0 < 2 or c.rowspan != 1 or c.nested or any(v.c0 >= c.c0 for v in spans):
        return False
    prev_map = {(v.c0, v.colspan): v for v in prev.cells if v.r0 + v.rowspan == prev.nrows}
    if any((v.c0, v.colspan) not in prev_map for v in spans + [c]):
        return False
    old = prev_map[c.c0, c.colspan]
    left, right = old.text.strip(), c.text.strip()
    if not left or left == right or old.nested:
        return False
    ids = re.findall("（([0-9]+)）", left)
    rhs = re.match("（([0-9]+)）", right)
    consecutive = bool(ids and rhs and int(ids[-1]) + 1 == int(rhs[1]))
    if not consecutive and (
        left.endswith(("。", "；", "！", "？", ":", "：")) or rhs or left.endswith(right) or len(left) < 6
    ):
        return False
    if not consecutive and len(right) > 12 and not re.match(r"^[\u3400-\u9fff]", right):
        return False
    # Carry the row id in the left columns through the rest of the rowspan.
    for v in spans:
        prev_map[v.c0, v.colspan].rowspan += v.rowspan - 1
    old.text = left + ("\n" if consecutive else "") + right
    old.refs = (old.refs or []) + (c.refs or [])
    audit.append(
        dict(kind="carry_span", page=nxt.page, bbox=nxt.bbox, before=[left[-20:], right[:20]], col=c.c0)
    )
    return True


def note_bridge(items, nxt, audit):
    # A numbered bottom note is not table data. Keep it between tables, moving
    # only the uniquely aligned leading fragment back into its source clause.
    if nxt.ncols != 3 or nxt.nrows < 3 or len(items) < 2 or items[-1][0] != "line":
        return
    j = len(items) - 1
    while j >= 0 and items[j][0] == "line" and len(items) - j <= 3 and items[j][1].page == nxt.page - 1:
        j -= 1
    if j < 0 or items[j][0] != "table" or j == len(items) - 1:
        return
    prev = items[j][1]
    note = items[j + 1][1]
    if (
        prev.end_page + 1 != nxt.page
        or note.page != prev.end_page
        or note.y0 < note.page_h * 0.83
        or prev.ncols != nxt.ncols
        or nxt.bbox[1] > nxt.page_h * 0.18
        or grid_header(prev, 0) != grid_header(nxt, 0)
        or max(abs(a - b) for a, b in zip(prev.col_edges, nxt.col_edges)) > 2
    ):
        return
    mark = re.match(r"^\s*(\d+)\s+", note.text)
    end = grid_header(prev, prev.nrows - 1)
    if not mark or len(end) != 3 or not end[1][2].endswith(mark[1]):
        return
    first = [c for c in nxt.cells if c.r0 == 1]
    if (
        len(first) != 3
        or any(c.rowspan != 1 or c.colspan != 1 for c in first)
        or first[0].text
        or first[1].text
        or not first[2].text
    ):
        return
    last = next(c for c in prev.cells if c.r0 == prev.nrows - 1 and c.c0 == 2)
    last.text += "\n" + first[2].text
    last.refs += first[2].refs
    prev.end_page = nxt.page
    prev.last_bbox = (nxt.bbox[0], nxt.bbox[1], nxt.bbox[2], first[2].refs[-1]["bbox"][3])
    nxt.cells = [c for c in nxt.cells if c.r0 != 1]
    for c in nxt.cells:
        if c.r0 > 1:
            c.r0 -= 1
    nxt.nrows -= 1
    audit.append(dict(kind="note_bridge", page=nxt.page, clause=end[0][2], note=mark[1]))


def repeatable(tb):
    labels = [a[2] for a in grid_header(tb, 0)]
    if len(labels) < 2 or sum(bool(v) for v in labels) < 2 or max(map(len, labels)) > 35:
        return False
    # Repeat only headers actually observed more than once in the source.
    return any(c.r0 == 0 and any(z.get("repeat") for z in (c.refs or [])) for c in tb.cells)


def numbered_continuation(left, right):
    import re

    ids = re.findall(r"[（(]([0-9]+)[）)]", left)
    m = re.match(r"\s*[（(]([0-9]+)[）)]", right)
    return bool(ids and m and int(ids[-1]) + 1 == int(m[1]))
