"""Use PDF geometry to separate form lines from ink emphasis and grid edges."""

import re
from collections import defaultdict
from copy import deepcopy
from difflib import SequenceMatcher

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree as E


def merged(segs):
    # Group baselines before sorting by x. Two distant segments must not eat each other.
    rows = []
    for x, r, y in sorted(segs, key=lambda e: e[2]):
        if not rows or y - rows[-1][0][2] > 1.35:
            rows.append([])
        rows[-1].append((x, r, y))
    out = []
    for row in rows:
        cur = []
        for x, r, y in sorted(row):
            if cur and x <= cur[-1][1] + 1:
                a, b, t = cur[-1]
                cur[-1] = (a, max(b, r), min(t, y))
            else:
                cur.append((x, r, y))
        out.extend(cur)
    return out


def standalone(raw, segments, lines, w, h, p, audit, Line, Span):
    # Word's all-space runs are intentionally skipped during text extraction.
    # Only restore a free-standing rule if matching spaces were actually painted there.
    blanks = [
        sp
        for b in raw["blocks"]
        for line in b.get("lines", [])
        for sp in line["spans"]
        if not sp["text"].strip() and len(sp["text"]) >= 2
    ]
    for x, r, y in segments:
        if r - x < 10 or y > h or y < 0:
            continue
        if any(
            line.y0 + 2 <= y <= line.y1 + 4.8
            and x <= line.x1 + max(60, 5 * line.avg_size)
            and r >= line.x0 - max(60, 5 * line.avg_size)
            for line in lines
        ):
            continue
        sp = next(
            (
                s
                for s in blanks
                if -0.5 <= y - s["origin"][1] <= 4
                and min(r, s["bbox"][2]) - max(x, s["bbox"][0]) > 0.44 * (r - x)
                and abs(x - s["bbox"][0]) < 2
                and abs(r - x - len(s["text"]) * s["size"] * 0.5) < max(3, (r - x) * 0.55)
            ),
            None,
        )
        if not sp:
            continue
        a, b, c, d = sp["bbox"]
        size = sp["size"]
        run = Span(sp["text"], a, b, c, d, size, False)
        run._coords = [(t["bbox"][0], t["bbox"][2]) for t in sp["chars"]]
        run._baseline = sp["origin"][1]
        line = Line(p, a, b, c, d, [run], size, False, w, h)
        line._form_blank = True
        lines.append(line)
        audit.append(dict(kind="standalone_blank", page=p, bbox=[x, y, r, y]))


def rgb(value):
    return "".join("%02X" % max(0, min(255, round(v * 255))) for v in value)


def geometry(drawings, w, h, raw):
    bars = []
    paint = []
    slants = []
    for dr in drawings:
        r = dr["rect"]
        color = dr.get("fill")
        if (
            color
            and len(color) == 3
            and max(color) - min(color) > 0.2
            and dr.get("fill_opacity", 1) > 0.8
            and r.height >= 4
            and r.height < 65
            and r.width > 1
        ):
            paint.append((list(r), rgb(color)))
        if (
            dr.get("type") not in ("s", "fs")
            or dr.get("color") == (1, 1, 1)
            or dr.get("stroke_opacity", 1) < 0.3
        ):
            continue
        for it in dr["items"]:
            if it[0] != "l":
                continue
            (x, y), (u, v) = sorted([it[1], it[2]], key=lambda a: a.x)
            if not (0 <= y <= h and 0 <= x <= w):
                continue
            if u - x >= 4 and abs(y - v) < 1:
                bars.append((x, u, (y + v) / 2))
            if u - x > 8 and v - y > 8:
                slants.append([x, y, u, v])
    spaces = [
        (s["bbox"][0], s["origin"][1], s["bbox"][2], len(s["text"]))
        for b in raw["blocks"]
        for line in b.get("lines", [])
        for s in line["spans"]
        if len(s["text"]) >= 4 and not s["text"].strip()
    ]
    return merged(bars), paint, slants, spaces


def tokens(spans, paint, normalize):
    result = []
    for sp in spans:
        for char, (x, y, r, b) in zip(sp["text"], sp["glyphs"]):
            if char.isspace() or char == "_":
                continue
            cx = (x + r) / 2
            cy = (y + b) / 2
            bg = next((col for (a, t, u, v), col in paint if a <= cx <= u and t <= cy <= v), None)
            result.append((normalize(char), cx, cy, sp["base"], sp["color"], bg, sp["size"], x, r))
    return result


def clean(s):
    return re.sub(r"[\s_]", "", s)


def match_indices(s, t):
    if s == t:
        return dict(enumerate(range(len(s))))
    return {
        i + h: j + h
        for i, j, n in SequenceMatcher(None, s, t, autojunk=False).get_matching_blocks()
        for h in range(n)
    }


def decorate(model, geom, normalize):
    blocks = model["blocks"]
    audit = model["audit"]
    pages = defaultdict(list)
    for b in blocks:
        if b["kind"] == "image":
            continue
        for c in b.get("cells", [b]):
            for a in c.get("refs", []) or []:
                if not a.get("repeat"):
                    pages[a["page"]].append((b, c, a))
    affected = defaultdict(list)
    for pn, refs in pages.items():
        bars, paint, slants, spaces = geom[pn - 1]
        src = model["source"][pn - 1]
        if not (bars or paint or slants or any(sp["color"] for sp in src)):
            continue
        glyphs = tokens(src, paint, normalize)
        edge = [a for a in audit if a.get("page") == pn and a["kind"] == "edge_glyph"]
        for b, c, a in refs:
            x, y, r, t = a["bbox"]
            istable = b["kind"] == "table"
            nested = c.get("nested")
            if nested and slants:
                for nc in nested["cells"]:
                    if nc["r0"] or nc["c0"]:
                        continue
                    for sub in nc["refs"]:
                        if sub["page"] != pn:
                            continue
                        left, top, end, bot = sub["bbox"]
                        height = bot - top
                        paths = sorted(
                            [
                                seg
                                for seg in slants
                                if abs(seg[0] - left) < 3
                                and abs(seg[2] - end) < 5
                                and abs(seg[3] - bot) < max(3, height * 0.12)
                                and top - 2 <= seg[1] < bot - 5
                            ],
                            key=lambda e: e[1],
                        )
                        if not paths or abs(paths[0][1] - top) > 3:
                            continue
                        labels = [v for v in re.split(r"\s+", nc["text"]) if v]
                        if len(paths) == 2 and len(labels) == 2:
                            words = [
                                sp["text"].strip()
                                for sp in src
                                if left <= sp["bbox"][0] <= end
                                and top <= sp["bbox"][1] <= bot
                                and sp["text"].strip()
                            ]
                            if clean("".join(words)) == clean(nc["text"]) and len(words) == 3:
                                labels = words
                        if len(paths) == 1 and len(labels) == 1:
                            # Two labels may share the same PDF text run with a baseline change.
                            gs = [g for g in glyphs if left <= g[1] <= end and top <= g[2] <= bot]
                            groups = []
                            for g in sorted(gs, key=lambda e: (round(e[3], 1), e[1])):
                                if not groups or abs(groups[-1][0][3] - g[3]) > 1.5:
                                    groups.append([])
                                groups[-1].append(g)
                            words = ["".join(g[0] for g in row) for row in groups]
                            if "".join(words) == clean(nc["text"]):
                                labels = words
                        if len(paths) + 1 == len(labels):
                            nc["corner"] = dict(labels=labels, paths=paths, box=sub["bbox"])
                            audit.append(
                                dict(kind="diagonal", page=pn, labels=labels, bbox=sub["bbox"], paths=paths)
                            )
                        else:
                            model["warnings"].append(dict(page=pn, reason="review diagonal header"))
            strokes = []
            if istable and not b.get("layout"):
                for left, u, v in bars:
                    if not (x + 1 <= left and u <= r - 1 and y + 2 < v < t - 2):
                        continue
                    if nested and any(
                        q["page"] == pn
                        and q["bbox"][0] - 2 <= (left + u) / 2 <= q["bbox"][2] + 2
                        and q["bbox"][1] - 2 <= v <= q["bbox"][3] + 2
                        for cell in nested["cells"]
                        for q in cell["refs"]
                    ):
                        continue
                    strokes.append((left, u, v))
            if not istable and not paint and not any(g[4] for g in glyphs):
                continue
            gs = [g for g in glyphs if x - 0.04 <= g[1] < r + 0.04 and y - 0.04 <= g[2] < t + 0.04]
            if not gs:
                continue
            if istable and edge and not c.get("nested"):
                for e in edge:
                    if not e.get("after") or clean(e["after"]) not in clean(a["text"]):
                        continue
                    ex, ey, eu, ev = e["bbox"]
                    if abs(ex - r) > 4 or not y <= (ey + ev) / 2 < t:
                        continue
                    extra = [
                        z
                        for z in glyphs
                        if ex <= z[1] <= eu and ey <= z[2] <= ev and z not in gs and z[0] == e["after"][-1]
                    ]
                    if len(extra) == 1:
                        gs.append(extra[0])
                        gs.sort(key=lambda z: (round(z[3] / 3), z[1]))
            if istable and not nested and not b.get("layout"):
                for u, v, e, n in spaces:
                    if not (x < u < e < r + 1 and y < v < t):
                        continue
                    if any(abs(v - yy) < 5 and min(e, rr) - max(u, xx) > 3 for xx, rr, yy in strokes):
                        continue
                    row = [z for z in gs if abs(v - z[3]) < 2]
                    if (
                        row
                        and abs(row[-1][8] - u) < 2
                        and row[-1][0] in "：:）)"
                        and row[-1] is gs[-1]
                        and clean(c["text"]).endswith(row[-1][0])
                        and c["refs"][-1] is a
                    ):
                        c["tail_spaces"] = n
                        audit.append(
                            dict(
                                kind="trailing_space",
                                block=b["id"],
                                page=pn,
                                row=c["r0"],
                                col=c["c0"],
                                length=n,
                                bbox=[u, v, e, v],
                            )
                        )
                        if (
                            len(row) < len(gs)
                            and gs[-len(row) - 1][0] in "）)"
                            and clean(c["text"]).endswith("".join(z[0] for z in row))
                        ):
                            c["break_tail"] = len(row)
            if (
                not strokes
                and not any(g[4] or g[5] for g in gs)
                and not (
                    istable
                    and not nested
                    and any(abs(g[3] - h[3]) < 2 and h[7] - g[8] > 11 for g, h in zip(gs, gs[1:]))
                )
            ):
                continue
            affected[b["id"]].append((c, a, gs, strokes))
    for idx, entries in affected.items():
        b = blocks[idx]
        offsets = {}
        base = 0
        styles = {}
        pending = defaultdict(list)
        for c in b.get("cells", [b]):
            ref_pos = 0
            for a in c.get("refs", []) or []:
                if a.get("repeat"):
                    continue
                if c is b:
                    seg = "".join(z["text"] for z in b["lines"][len(offsets)]["spans"])
                else:
                    seg = a.get("text", "")
                offsets[id(a)] = (base, ref_pos, seg)
                ref_pos += len(clean(seg))
            base += len(clean(c["text"]))
        for c, a, gs, strokes in entries:
            start, off, seg = offsets[id(a)]
            src = "".join(g[0] for g in gs)
            target = clean(seg)
            lookup = match_indices(src, target)
            ul = set()
            for x, r, y in strokes:
                line = [(i, g) for i, g in enumerate(gs) if -1.1 <= y - g[3] <= 4.6]
                if not line:
                    continue
                ink = [i for i, g in line if x - 0.25 <= g[1] <= r + 0.25]
                ul.update(ink)
                if ink:
                    audit.append(
                        dict(
                            kind="cell_ink",
                            page=a["page"],
                            bbox=[x, y, r, y],
                            block=idx,
                            text="".join(gs[i][0] for i in ink),
                        )
                    )
                    continue
                if r - x < 6:
                    continue
                left = [i for i, g in line if g[1] < x]
                right = [i for i, g in line if r < g[1]]
                pos = lookup.get(left[-1], -2) + 1 if left else lookup.get(right[0], -1)
                if pos < 0 or (right and lookup.get(right[0]) != pos):
                    model["warnings"].append(
                        dict(page=a["page"], reason="check blank anchor", block=idx, bbox=[x, y, r, y])
                    )
                    continue
                size = line[0][1][6]
                n = max(1, min(44, round((r - x) / max(size * 0.54, 4))))
                next_line = bool(
                    left
                    and not right
                    and left[-1] + 1 < len(gs)
                    and abs(gs[left[-1] + 1][3] - gs[left[-1]][3]) > 4
                )
                pending[id(c)].append((off + pos, "_" * n + ("\n" if next_line else "")))
                audit.append(
                    dict(
                        kind="cell_blank",
                        page=a["page"],
                        block=idx,
                        row=c["r0"],
                        col=c["c0"],
                        bbox=[x, y, r, y],
                        at=off + pos,
                        mark="_" * n,
                    )
                )
            if c is not b and not c.get("nested") and "_" not in seg and b.get("layout") != "stream_table":
                for i, (g, h) in enumerate(zip(gs, gs[1:])):
                    gap = h[7] - g[8]
                    if (
                        abs(g[3] - h[3]) >= 2
                        or gap < max(11, 1.15 * g[6])
                        or i not in lookup
                        or lookup[i] + 1 != lookup.get(i + 1)
                    ):
                        continue
                    if any(abs(v - g[3]) < 5 and left < h[7] and u > g[8] for left, u, v in strokes):
                        continue
                    pos = off + lookup[i] + 1
                    n = min(38, max(2, round(gap / (g[6] * 0.5))))
                    pending[id(c)].append((pos, " " * n))
                    audit.append(
                        dict(
                            kind="cell_space",
                            page=a["page"],
                            block=idx,
                            row=c["r0"],
                            col=c["c0"],
                            bbox=[g[8], g[3], h[7], g[3]],
                            at=pos,
                            length=n,
                        )
                    )
            for i, g in enumerate(gs):
                if i in lookup and (g[4] or g[5] or i in ul):
                    styles[start + off + lookup[i]] = (g[0], g[4], g[5], i in ul)
        if styles:
            b["accents"] = {str(key): v for key, v in styles.items()}
        if pending:
            for c in b["cells"]:
                if id(c) not in pending:
                    continue
                txt = c["text"]
                indices = [i for i, v in enumerate(txt) if not v.isspace() and v != "_"]
                for pos, mark in sorted(pending[id(c)], reverse=True):
                    j = indices[pos - 1] + 1 if pos else 0
                    txt = txt[:j] + mark + txt[j:].lstrip(" \n" if mark.endswith("\n") else " ")
                c["text"] = txt
            b["text"] = "\n".join(c["text"] for c in b["cells"])

    for b in blocks:
        if b["kind"] != "table":
            continue
        for c in b["cells"]:
            if c.get("tail_spaces"):
                text = c["text"].rstrip()
                if c.get("break_tail"):
                    first = [i for i, ch in enumerate(text) if ch.strip()][-c["break_tail"]]
                    text = text[:first].rstrip() + "\n" + text[first:]
                c["text"] = text + " " * c["tail_spaces"]
        b["text"] = "\n".join(c["text"] for c in b["cells"])


def write_accents(doc, model):
    # Split runs only at actual style transitions. Body text and row indices stay unchanged.
    for b, node in zip(model["blocks"], doc._element.body):
        accents = b.get("accents")
        if not accents:
            continue
        i = 0
        done = 0
        for run in list(node.iter(qn("w:r"))):
            text = run.find(qn("w:t"))
            if text is None or not text.text:
                continue
            chunks = []
            for ch in text.text:
                effect = None
                if ch.strip() and ch != "_":
                    hit = accents.get(str(i))
                    i += 1
                    if hit and hit[0] == ch:
                        effect = hit[1:]
                        done += 1
                if chunks and chunks[-1][0] == effect:
                    chunks[-1][1] += ch
                else:
                    chunks.append([effect, ch])
            if len(chunks) == 1 and not chunks[0][0]:
                continue
            for effect, part in chunks:
                new = deepcopy(run)
                tx = new.find(qn("w:t"))
                tx.text = part
                tx.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                if effect:
                    col, bg, ul = effect
                    prop = new.get_or_add_rPr()
                    if col:
                        prop.get_or_add_color().set(qn("w:val"), "%06X" % col)
                    if ul:
                        prop.get_or_add_u().set(qn("w:val"), "single")
                    if bg:
                        sh = OxmlElement("w:shd")
                        sh.set(qn("w:val"), "clear")
                        sh.set(qn("w:fill"), bg)
                        prop.append(sh)
                run.addprevious(new)
            run.getparent().remove(run)
        if done != len(accents):
            model["warnings"].append(
                dict(page=b["page"], reason="accent offsets", missing=len(accents) - done, block=b["id"])
            )


def clip_rules(raw, rows, mat, audit, pno):
    for ri, row in enumerate(mat):
        for ci, txt in enumerate(row):
            if "_" not in txt or ci >= len(rows[ri].cells):
                continue
            box = rows[ri].cells[ci]
            if not box:
                continue
            x, y, r, b = box
            hits = [
                (a + u) / 2
                for bl in raw["blocks"]
                for line in bl.get("lines", [])
                for sp in line["spans"]
                for c in sp["chars"]
                if c["c"] == "_"
                for a, t, u, v in [c["bbox"]]
                if x <= (a + u) / 2 < r and y <= (t + v) / 2 < b
            ]
            if not hits and re.match("^_{2,}", txt) and ri == 0:
                row[ci] = txt.lstrip("_")
                audit.append(
                    dict(kind="outside_underscores", page=pno, bbox=box, before=txt, after=row[ci])
                )


def diagonal(tc, corner, width):
    words = corner["labels"]
    two = len(words) == 3
    lines = [(words[0] + " ", words[1]), (words[2],)] if two else [(words[0],), (words[1],)]
    for i, parts in enumerate(lines):
        p = OxmlElement("w:p")
        fmt = OxmlElement("w:pPr")
        sp = OxmlElement("w:spacing")
        for k, v in [
            ("before", str(200 if two and i == 0 else 0)),
            ("after", str(860 if two and i == 0 else 0)),
            ("line", "280"),
            ("lineRule", "exact"),
        ]:
            sp.set(qn("w:" + k), v)
        if len(parts) > 1:
            tabs = OxmlElement("w:tabs")
            tab = OxmlElement("w:tab")
            tab.set(qn("w:val"), "right")
            tab.set(qn("w:pos"), str(width - 140))
            tabs.append(tab)
            fmt.append(tabs)
        fmt.append(sp)
        jc = OxmlElement("w:jc")
        jc.set(qn("w:val"), "left" if two or i else "right")
        fmt.append(jc)
        p.append(fmt)
        if i == 0:
            for n, seg in enumerate(corner["paths"]):
                # WordprocessingShape line is attached to the first paragraph, not the page.
                w = width / 20 - 4
                h = 88 if two else 39
                delta = 0 if not n else (seg[1] - corner["box"][1]) / (corner["box"][3] - corner["box"][1])
                yoff = -5 if two else -6
                xoff = 0
                dx = round(w * 12700)
                dy = round(h * (1 - delta) * 12700)
                offset = round((delta * h + yoff) * 12700)
                rid = 41000 + round(corner["box"][1]) * 2 + n
                run = OxmlElement("w:r")
                run.append(
                    E.fromstring(f'''<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="2" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column"><wp:posOffset>{xoff}</wp:posOffset></wp:positionH><wp:positionV relativeFrom="paragraph"><wp:posOffset>{offset}</wp:posOffset></wp:positionV>
<wp:extent cx="{dx}" cy="{dy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>
<wp:docPr id="{rid}" name="Header line {rid}"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp><wps:cNvSpPr/><wps:spPr>
<a:xfrm><a:off x="0" y="0"/><a:ext cx="{dx}" cy="{dy}"/></a:xfrm><a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:ln w="6350"><a:solidFill><a:srgbClr val="303030"/></a:solidFill></a:ln></wps:spPr>
<wps:bodyPr/></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing>''')
                )
                p.append(run)
        for j, part in enumerate(parts):
            run = OxmlElement("w:r")
            if j:
                run.append(OxmlElement("w:tab"))
            tx = OxmlElement("w:t")
            tx.text = part
            tx.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            run.append(tx)
            p.append(run)
        tc.append(p)


def symbol_fonts(doc):
    # Prevent color emoji fallback from masking the PDF's foreground color.
    for run in list(doc._element.body.iter(qn("w:r"))):
        tx = run.find(qn("w:t"))
        if tx is None or not tx.text or not re.search("[☑☐☒]", tx.text):
            continue
        for part in re.split("([☑☐☒])", tx.text):
            if not part:
                continue
            nxt = deepcopy(run)
            child = nxt.find(qn("w:t"))
            child.text = part
            child.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            if part in "☑☐☒":
                f = nxt.get_or_add_rPr().get_or_add_rFonts()
                for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
                    f.set(qn("w:" + attr), "DejaVu Sans")
            run.addprevious(nxt)
        run.getparent().remove(run)


def group_blanks(doc, model):
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph

    body = list(doc._element.body)
    for i, b in enumerate(model["blocks"]):
        if (
            i
            and b["kind"] == "paragraph"
            and re.fullmatch("_{3,}", b["text"])
            and body[i - 1].tag == qn("w:p")
            and b["page"] == model["blocks"][i - 1]["page"]
        ):
            prev = Paragraph(body[i - 1], doc).paragraph_format
            prev.keep_with_next = True
            prev.space_after = Pt(0)
            Paragraph(body[i], doc).paragraph_format.space_before = Pt(0)


def align_form_lines(model):
    blocks = model["blocks"]
    for item in model["audit"]:
        if item["kind"] != "standalone_blank":
            continue
        x, y, r, _ = item["bbox"]
        for j, b in enumerate(blocks):
            if b["page"] != item["page"] or b["kind"] != "paragraph" or not re.fullmatch("_+", b["text"]):
                continue
            if abs(b["bbox"][0] - x) > 1 or abs(b["bbox"][3] - y) > 5:
                continue
            if j and j + 1 < len(blocks):
                before, after = blocks[j - 1], blocks[j + 1]
                if all(
                    q["kind"] == "paragraph" and q["page"] == b["page"] and abs(q["bbox"][0] - x) < 2
                    for q in [before, after]
                ):
                    after.update(align=before["align"], centered=before["centered"])
            # Keep the blank in proportion to its label after type-size normalization.
            count = round((r - x) / max(3.5, b["lines"][0]["avg_size"] * 0.40))
            if count > len(b["text"]):
                b["text"] = b["lines"][0]["spans"][0]["text"] = "_" * min(55, count)
            break
