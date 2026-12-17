"""Restore inner tables whose only part on the previous page was the header."""

from dataclasses import replace

from .boundary import ruled_tables


def _clean(text):
    return "".join((text or "").split())


def _close(xs, ys):
    return len(xs) == len(ys) and all(abs(a - b) < 1.5 for a, b in zip(xs, ys))


def restore(prev, nxt, pdf, audit):
    """Only collapse an exact rectangular inner grid. Leave ambiguous pairs intact."""
    last = prev.ncols - 1
    width = nxt.ncols - prev.ncols - 1
    if not (
        last >= 2
        and 2 <= width <= 12
        and nxt.page == prev.end_page + 1
        and nxt.page == nxt.end_page
        and prev.last_bbox[3] >= 0.76 * prev.page_h
        and nxt.bbox[1] <= 0.24 * nxt.page_h
        and nxt.nrows >= 4
        and len(nxt.col_edges) == nxt.ncols + 1
        and _close(prev.col_edges, nxt.col_edges[: last + 1] + nxt.col_edges[-1:])
    ):
        return False
    old = {(c.r0, c.c0): c for c in prev.cells}
    new = {(c.r0, c.c0): c for c in nxt.cells}
    owner = old.get((prev.nrows - 1, last))
    if not (
        owner
        and owner.rowspan == owner.colspan == 1
        and owner.refs
        and not owner.nested
        and owner.refs[-1]["page"] == prev.end_page
    ):
        return False
    # Outer header labels must be repeated verbatim. The expanded last column
    # encloses the inner rows between empty left/right margins.
    for col in range(prev.ncols):
        a, b = old.get((0, col)), new.get((0, col))
        if not (
            a
            and b
            and a.rowspan == b.rowspan == a.colspan == 1
            and _clean(a.text)
            and _clean(a.text) == _clean(b.text)
            and b.colspan == (1 if col < last else width + 2)
        ):
            return False
    if (1, last) not in new:
        return False
    rows = new[1, last].rowspan
    if not (2 <= rows < nxt.nrows - 1 and (rows + 1, 0) in new and _clean(new[rows + 1, 0].text)):
        return False
    for col in [*range(last + 1), nxt.ncols - 1]:
        c = new.get((1, col))
        if not (c and c.rowspan == rows and c.colspan == 1 and not _clean(c.text) and not c.nested):
            return False
    # Changes in grid width outside the run of inner cells are disallowed.
    remaining = [c for c in nxt.cells if not 1 <= c.r0 <= rows]
    if any(
        c.c0 > last
        or (c.c0 == last and c.colspan != width + 2)
        or (c.c0 < last and c.c0 + c.colspan > last)
        for c in remaining
    ):
        return False
    edges = nxt.col_edges[last + 1 : -1]
    data = []
    for row in range(1, rows + 1):
        for col in range(width):
            c = new.get((row, last + 1 + col))
            if not (
                c
                and c.rowspan == c.colspan == 1
                and _clean(c.text)
                and not c.nested
                and c.refs
                and len(c.refs) == 1
            ):
                return False
            ref = c.refs[0]
            if (
                ref["page"] != nxt.page
                or not _close(ref["bbox"][::2], edges[col : col + 2])
                or _clean(ref.get("text")) != _clean(c.text)
            ):
                return False
            data.append(replace(c, c0=col))
    if len(nxt.cells) - len(remaining) != len(data) + last + 2:
        return False
    # A separate one-row subgrid at the bottom of the previous outer cell
    # must prove both column boundaries and the unique text suffix.
    page = pdf[prev.end_page - 1]
    finder = ruled_tables(page, horizontal_strategy="lines_strict")
    candidates = []
    for tb in finder.tables:
        if tb.row_count != 1 or tb.col_count != width or abs(tb.bbox[3] - owner.refs[-1]["bbox"][3]) >= 2:
            continue
        boxes = tb.rows[0].cells
        if not all(boxes) or not _close([box[0] for box in boxes] + [boxes[-1][2]], edges):
            continue
        names = tb.extract()[0]
        if not all(_clean(name) for name in names):
            continue
        header = "".join(map(_clean, names))
        if not _clean(owner.text).endswith(header) or _clean(owner.text).count(header) != 1:
            continue
        candidates.append((tb.bbox, boxes, names))
    if len(candidates) != 1:
        return False
    bbox, boxes, names = candidates[0]
    labels = [
        type(owner)(
            r0=0,
            c0=i,
            rowspan=1,
            colspan=1,
            text=label,
            refs=[dict(page=prev.end_page, bbox=list(boxes[i]), text=label)],
        )
        for i, label in enumerate(names)
    ]
    tail = (edges[0], data[0].refs[0]["bbox"][1], edges[-1], data[-1].refs[0]["bbox"][3])
    inner = type(prev)(
        page=prev.end_page,
        end_page=nxt.page,
        bbox=bbox,
        last_bbox=tail,
        col_edges=edges,
        nrows=rows + 1,
        ncols=width,
        cells=labels + data,
        page_w=prev.page_w,
        page_h=prev.page_h,
    )
    appended = "\n".join(c.text for c in data)
    joined = owner.text.rstrip() + "\n" + appended
    wanted = "".join(_clean(c.text) for c in inner.cells)
    if len(wanted) < 12 or _clean(joined).count(wanted) != 1:
        return False
    adjusted = [
        replace(c, r0=c.r0 - rows if c.r0 else 0, colspan=1 if c.c0 == last else c.colspan)
        for c in remaining
    ]
    # Source refs remain per-cell in the child. The parent has one new page
    # fragment so flattened consumers see each token exactly once.
    owner.nested = inner
    owner.text = joined
    owner.refs = owner.refs + [dict(page=nxt.page, bbox=list(tail), text=appended)]
    nxt.cells = adjusted
    nxt.col_edges = nxt.col_edges[: last + 1] + nxt.col_edges[-1:]
    nxt.ncols = prev.ncols
    nxt.nrows -= rows
    if audit is not None:
        audit.append(
            dict(
                kind="nested_continuation",
                page=nxt.page,
                bbox=tail,
                header_page=prev.end_page,
                header_bbox=bbox,
                rows=rows + 1,
                cols=width,
                row=owner.r0,
                col=owner.c0,
            )
        )
    return True
