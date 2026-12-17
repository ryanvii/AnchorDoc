"""Conservative numeric stream tables with source rectangles for every value.

Inspired by pdf2docx TablesConstructor.stream_tables (see THIRD_PARTY).
Here column support comes from the last digit on successive baselines. No
cell may be synthesized by copying or normalizing a neighbouring amount.
"""

import re
from collections import Counter
from dataclasses import dataclass
from statistics import median

_NUMBER = re.compile(r"(?:[(（]?[+−-]?\d[\d,.]*(?:[%％])?[)）]?|[–—−-])")
_MONEY = "$€£¥￥"
_YEAR = re.compile(r"(?:19|20)\d\d年?")


@dataclass(frozen=True)
class Part:
    x: float
    y: float
    r: float
    b: float
    text: str


def _parts(line):
    for span in line.spans:
        coords = span._coords
        if len(coords) != len(span.text):
            return
        # Accounting exports sometimes glue the NEXT currency symbol to
        # the end of an amount. Split markers using real glyph positions.
        for m in re.finditer(r"[$€£¥￥]|[^\s$€£¥￥]+", span.text):
            yield Part(coords[m.start()][0], span.y0, coords[m.end() - 1][1], span.y1, m[0])


def _rows(lines):
    rows = []
    for line in sorted(lines, key=lambda a: a.spans[0]._baseline):
        base = line.spans[0]._baseline
        if not rows or base - rows[-1][0] > 2.2:
            rows.append((base, [], []))
        rows[-1][1].append(line)
        rows[-1][2].extend(_parts(line))
    for _, _, parts in rows:
        parts.sort(key=lambda t: t.x)
    return rows


def _amounts(parts):
    # Only a trailing sequence of separated values is a candidate.
    values = []
    for p in reversed(parts):
        if p.text in _MONEY:
            continue
        if not _NUMBER.fullmatch(p.text) or (values and values[-1].x - p.r < 3):
            break
        values.append(p)
    return values[::-1]


def _anchors(rows, width):
    votes = []
    for i, (_, _, parts) in enumerate(rows):
        values = _amounts(parts)
        if len(values) >= 2:
            votes.extend((v.r, i) for v in values if v.x > width * 0.24)
    clusters = []
    for x, i in sorted(votes):
        if not clusters or x - clusters[-1][0][0] > 12:
            clusters.append([])
        clusters[-1].append((x, i))
    return [median(x for x, _ in group) for group in clusters if len({i for _, i in group}) >= 4]


def _match(parts, ends):
    found = {}
    for p in _amounts(parts):
        i = min(range(len(ends)), key=lambda j: abs(ends[j] - p.r))
        if abs(ends[i] - p.r) <= 12 and i not in found:
            found[i] = p
    return found


def _join(parts):
    value = ""
    for i, p in enumerate(parts):
        if i and p.x - parts[i - 1].r > 1 and parts[i - 1].text not in _MONEY:
            value += " "
        value += p.text
    return value


def _candidate(rows, first, last, ends, matches, width):
    support = Counter(j for i in range(first, last + 1) for j in matches[i])
    active = sorted(j for j in support if support[j] >= max(4, (last - first + 1) * 0.40))
    if not 2 <= len(active) <= 10:
        return
    # A right-aligned year header can vote for the very same anchors
    # as the amounts. Count it as a header only when years form a series
    # and the body contains non-year amounts.
    years = [matches[first][j].text for j in active if j in matches[first]]
    if len(years) == len(active) and all(_YEAR.fullmatch(y) for y in years):
        dates = [int(y[:4]) for y in years]
        steps = {b - a for a, b in zip(dates, dates[1:])}
        if steps in ({1}, {-1}) and any(
            not _YEAR.fullmatch(matches[i][j].text)
            for i in range(first + 1, last + 1)
            for j in active
            if j in matches[i]
        ):
            first += 1
    anchors = [ends[j] for j in active]
    if any(b - a < 28 for a, b in zip(anchors, anchors[1:])):
        return
    values = [matches[i][active[0]] for i in range(first, last + 1) if active[0] in matches[i]]
    label_end = min(v.x for v in values)
    # Vertical cuts are constrained by the empty space between columns.
    # Uncertain textual fragments inside a numeric column veto the table.
    widths = [b - a for a, b in zip(anchors, anchors[1:])]
    edges = [min(label_end - 1, anchors[0] - 0.91 * median(widths))] + [a + 4 for a in anchors[:-1]]
    if edges[0] < width * 0.13:
        return
    full = 0
    distinct = set()
    for idx in range(first, last + 1):
        found = matches[idx]
        if all(j in found for j in active):
            full += 1
            distinct.add(tuple(found[j].text for j in active))
    if full < 3 or len(distinct) < 2:
        return
    # Include the closest aligned header. Avoid consuming narrative above it.
    head = None
    for i in range(first - 1, max(-1, first - 5), -1):
        parts = rows[i][2]
        if rows[i + 1][0] - rows[i][0] > 24:
            break
        if not parts:
            continue
        assigned = [p for p in parts if p.x >= edges[0] - 5]
        if (
            len(assigned) == len(active)
            and all(edges[k] - 6 <= p.x and p.r < anchors[k] + 12 for k, p in enumerate(assigned))
            and (
                all(_YEAR.fullmatch(p.text) for p in assigned)
                or all(any(c.isalpha() for c in p.text) for p in assigned)
            )
        ):
            head = i
            break
        if assigned:
            break
    if head is None and (full < 5 or len(active) < 3):
        return
    start = head if head is not None else first
    cells = []
    used = []
    evidence = 0
    labels = 0
    for i in range(start, last + 1):
        _, lines, parts = rows[i]
        if not parts:
            return
        if any(len(s._coords) != len(s.text) for line in lines for s in line.spans):
            return
        used.extend(lines)
        slots = [[] for _ in range(len(active) + 1)]
        if i == head:
            slots[0] = parts[: -len(active)]
            for k, p in enumerate(parts[-len(active) :], 1):
                slots[k].append(p)
        else:
            found = matches[i]
            mapped = {found[j]: k for k, j in enumerate(active, 1) if j in found}
            for pi, p in enumerate(parts):
                if p in mapped:
                    slots[mapped[p]].append(p)
                elif p.text in _MONEY and pi + 1 < len(parts) and parts[pi + 1] in mapped:
                    slots[mapped[parts[pi + 1]]].append(p)
                elif p.r <= label_end + 1 and (not mapped or p.r <= min(a.x for a in mapped) + 1):
                    slots[0].append(p)
                else:
                    return
            if mapped and slots[0]:
                labels += 1
            if len(mapped) >= 2:
                evidence += 1
        if any(len(v) > 2 for v in slots[1:]):
            return
        cells.append(slots)
    if labels < max(3, evidence * 0.6):
        return
    score = round(
        0.55 * full / len(cells) + 0.25 * min(1, labels / evidence) + 0.20 * (head is not None), 3
    )
    if score < 0.55:
        return
    # Every non-space glyph must be owned exactly once.
    if Counter(c for lne in used for c in lne.text if not c.isspace()) != Counter(
        c for row in cells for parts in row for p in parts for c in p.text
    ):
        return
    return cells, used, anchors, score, head is not None


def _join_wrapped(grid):
    """Merge only label-only continuations within a line of their neighbour.
    Preserve independent rectangles, even when a label spans several lines.
    """
    result = []
    for row in grid:
        if result and row[0] and result[-1][0]:
            prev = result[-1]
            left = prev[0]
            last = left[-1]
            first = row[0][0]
            gap = first.y - last.b
            size = max(last.b - last.y, first.b - first.y)
            if (
                -0.2 * size <= gap <= 0.19 * size
                and not _join(left).endswith((":", "："))
                and (not any(prev[1:]) or not any(row[1:]))
                and last.r - left[0].x > size * 8
                and abs(first.x - left[0].x) < size * 3.4
            ):
                result[-1] = [left + row[0], *(prev[1:] if any(prev[1:]) else row[1:])]
                continue
        result.append(row)
    return result


def _cell(parts, pno):
    lines = []
    for p in parts:
        if not lines or p.y > lines[-1][0].y + 3:
            lines.append([])
        lines[-1].append(p)
    refs = []
    for line in lines:
        rect = [
            min(p.x for p in line),
            min(p.y for p in line),
            max(p.r for p in line),
            max(p.b for p in line),
        ]
        refs.append(dict(page=pno, bbox=rect, text=_join(line)))
    return " ".join(r["text"] for r in refs), refs


def _stacked(rows, first, anchors):
    """Collect stacked column names as whole lines. Leave shared group
    captions outside the table when the span is ambiguous."""
    if len(anchors) < 3:
        return None
    step = median(b - a for a, b in zip(anchors, anchors[1:]))
    centers = [x - step * 0.38 for x in anchors]
    slots = [[] for _ in centers]
    owned = []
    groups = {}
    for i in range(first - 1, max(-1, first - 7), -1):
        _, lines, _ = rows[i]
        if rows[i + 1][0] - rows[i][0] > 17:
            break
        assigned = []
        for line in lines:
            mid = (line.x0 + line.x1) / 2
            pairs = [
                n
                for n in range(len(centers) - 1)
                if slots[n]
                and slots[n + 1]
                and abs(mid - (centers[n] + centers[n + 1]) / 2) < 0.16 * step
                and line.x1 - line.x0 < 2 * step
            ]
            if len(pairs) == 1 and any(c.isalpha() for c in line.text):
                assigned.append((~pairs[0], line))
                continue
            col = min(range(len(centers)), key=lambda n: abs(centers[n] - mid))
            if (
                abs(mid - centers[col]) > step * 0.42
                or line.x1 - line.x0 > step * 0.95
                or not any(c.isalpha() for c in line.text)
            ):
                break
            assigned.append((col, line))
        if len(assigned) != len(lines):
            # A spanning heading above the first two subcolumns must
            # remain above the entire group, not in either numeric column.
            if len(assigned) < 1 and len(lines) == 1:
                break
            return None
        for col, line in assigned:
            if col < 0:
                groups.setdefault(~col + 1, [])[0:0] = list(_parts(line))
            else:
                if not slots[col]:
                    centers[col] = (line.x0 + line.x1) / 2
                slots[col][0:0] = list(_parts(line))
            owned.append(line)
    if not all(slots) or len(owned) < len(anchors):
        return None
    if len(groups) > 1 or any(len(s._coords) != len(s.text) for line in owned for s in line.spans):
        return None
    return [[], *slots], owned, groups


def detect(lines, width, height, pno, occupied, audit):
    from .engine import GridCellSpec, TableBlock

    if len(lines) < 8 or len(lines) > 1800:
        return []
    rows = _rows(lines)
    ends = _anchors(rows, width)
    if not 2 <= len(ends) <= 20:
        return []
    matches = [_match(parts, ends) for _, _, parts in rows]
    groups = []
    for i, m in enumerate(matches):
        if len(m) < 2:
            continue
        if not groups or i - groups[-1][-1] > 6 or rows[i][0] - rows[groups[-1][-1]][0] > 80:
            groups.append([])
        groups[-1].append(i)
    tables = []
    consumed = set()
    for group in groups:
        if len(group) < 4:
            continue
        candidate = _candidate(rows, group[0], group[-1], ends, matches, width)
        if not candidate:
            audit.append(dict(kind="stream_abstain", page=pno, rows=len(group)))
            continue
        grid, used, anchors, score, header = candidate
        groups_above = {}
        if not header:
            stack = _stacked(rows, group[0], anchors)
            if stack:
                grid.insert(0, stack[0])
                used.extend(stack[1])
                header = True
                groups_above = stack[2]
        x = min(lne.x0 for lne in used)
        y = min(lne.y0 for lne in used)
        r = max(lne.x1 for lne in used)
        b = max(lne.y1 for lne in used)
        if any(u < r and v < b and a > x and z > y for u, v, a, z in occupied):
            continue
        if any(id(lne) in consumed for lne in used):
            continue
        grid = _join_wrapped(grid)
        specs = []
        if groups_above:
            k, parts = next(iter(groups_above.items()))
            value, refs = _cell(parts, pno)
            specs.append(GridCellSpec(0, k, 1, 2, value, refs=refs))
        for i, row in enumerate(grid):
            for j, parts in enumerate(row):
                value, refs = _cell(parts, pno)
                row_idx = i + int(bool(groups_above))
                span = 1
                if groups_above and i == 0 and j not in (k, k + 1):
                    row_idx, span = 0, 2
                specs.append(GridCellSpec(row_idx, j, span, 1, value, refs=refs))
        nrows = len(grid) + int(bool(groups_above))
        box = (x, y, r, b)
        # DOCX widths are presentation hints, never evidence coordinates.
        step = median(c - a for a, c in zip(anchors, anchors[1:]))
        edges = [x, max(x + 40, anchors[0] - step)] + anchors[:-1] + [r]
        if any(a >= c for a, c in zip(edges, edges[1:])):
            continue
        table = TableBlock(pno, pno, box, box, edges, nrows, len(edges) - 1, specs, width, height)
        table._stream = True
        table._stream_header = header
        tables.append(table)
        consumed.update(map(id, used))
        audit.append(
            dict(
                kind="stream_table",
                page=pno,
                bbox=box,
                rows=nrows,
                columns=len(edges) - 1,
                score=score,
                header=header,
            )
        )
    if consumed:
        lines[:] = [line for line in lines if id(line) not in consumed]
    return tables
