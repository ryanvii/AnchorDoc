"""Experimental reconstruction of digital PDFs with page-local source coordinates."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import statistics
import tempfile
import time
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Pt

from . import boundary, figures, flow, nested_fix, stream, typography
from . import fields as formfields

_ZIP_MAGIC = b"PK\x03\x04"

# 数字 PDF 门禁阈值
_MIN_DIGITAL_AVG_CHARS = 12.0
_MIN_DIGITAL_TEXT_PAGE_RATIO = 0.45
_MAX_SCANNED_IMAGE_PAGE_RATIO = 0.50

# XML 1.0 非法控制字符
_XML_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_WS_RE = re.compile(r"\s+")
_PURE_ASCII_VAR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,2}$")

_PAGE_NUM_RE = re.compile(
    r"^(?:[-—·–\s]*第?\s*\d+\s*页(?:\s*[/／共]\s*\d+\s*页)?[-—·–\s]*|[-—·–]\s*\d+\s*[-—·–]|\d{1,4}\s*/\s*\d{1,4}|\d{1,4}|[IVXLCDMivxlcdm]{1,6})$"
)
_TOC_LEADER_RE = re.compile(r"[\.·…．]{4,}")
_CHAPTER_H1_RE = re.compile(
    r"^第\s*[一二三四五六七八九十百零\d]+\s*(?:章|部分|篇)(?:\s|$|[：:（(【\[—\-]|[\u4e00-\u9fff])"
)
_SECTION_H2_RE = re.compile(
    r"^(?:第\s*[一二三四五六七八九十百零\d]+\s*节|[一二三四五六七八九十]+、|附件\s*[一二三四五六七八九十\d]+|格式\s*[一二三四五六七八九十\d]+)"
)
_SUBSEC_H3_RE = re.compile(
    r"^(?:\d+\.\d+(?:\.\d+)?(?:\s|[\u4e00-\u9fff])|[（(][一二三四五六七八九十\d]+[）)]\s*[\u4e00-\u9fff])"
)
_NEW_PARA_PREFIX_RE = re.compile(
    r"^(?:第\s*[一二三四五六七八九十百零\d]+\s*[章节条部分篇]|[一二三四五六七八九十]+、|"
    r"[（(][一二三四五六七八九十\d]+[）)]|\d+[\.．、](?!\d)|\d+\.\d+|"
    r"[①②③④⑤⑥⑦⑧⑨⑩]|注\s*[：:]|说明\s*[：:]|特别提示|致\s*[：:]|"
    r"[^\W\d_][\w ]{0,14}[：:])"
)
_CELL_NEWLINE_START_RE = re.compile(
    r"^(?:[（(][一二三四五六七八九十\d]{1,3}[）)]|\d{1,2}[\.．、](?!\d)|[①②③④⑤⑥⑦⑧⑨⑩]|"
    r"[一二三四五六七八九十]{1,2}、|[^\W\d_][\w ]{0,14}[：:])"
)
_END_PUNCT = tuple("。；？！?!：:")


class PdfDirectIngestError(RuntimeError):
    """非扫描件 PDF 直解遇到不可处理文档（扫描件/加密/损坏）时抛出的可读错误。"""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json_atomic(path: str, payload: dict):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise


def _xml_safe(s: str) -> str:
    if not s:
        return ""
    return _XML_ILLEGAL_RE.sub("", s)


# Word/WPS 导出 PDF 中常见的 Wingdings / Symbol 私有区勾选框与项目符号映射
_PUA_SYMBOL_MAP = {
    "\uf052": "☑",  # Wingdings 2 checked box
    "\uf0fe": "☑",  # Wingdings checked box
    "\uf050": "☑",  # Wingdings 2 check mark
    "\uf0fc": "☑",  # Wingdings check mark
    "\uf054": "☑",  # Wingdings 2 boxed check
    "\uf0a3": "□",  # Wingdings 2 empty box
    "\uf0a8": "□",  # Wingdings empty box
    "\uf06f": "□",  # Wingdings hollow box
    "\uf071": "□",  # Wingdings hollow box
    "\uf0a1": "□",  # Wingdings hollow circle/box
    "\uf06c": "•",  # Wingdings bullet
    "\uf0b7": "•",  # Symbol bullet
    "\uf0a7": "•",  # Wingdings square bullet
}


def _normalize_cjk_radicals(s: str) -> str:
    """定向归一康熙部首（U+2E80..2FDF）、兼容汉字（U+F900..FAFF）及 Wingdings 私有区勾选框。

    绝不误伤全角标点、圆圈序号或常规正文字符。
    """
    if not s:
        return ""
    s = _xml_safe(s)
    out = []
    changed = False
    for ch in s:
        mapped = _PUA_SYMBOL_MAP.get(ch)
        if mapped is not None:
            out.append(mapped)
            changed = True
            continue
        cp = ord(ch)
        if (0x2E80 <= cp <= 0x2FDF) or (0xF900 <= cp <= 0xFAFF):
            out.append(unicodedata.normalize("NFKC", ch))
            changed = True
        else:
            out.append(ch)
    return "".join(out) if changed else s


def _norm_ws(s: str) -> str:
    return _WS_RE.sub("", s or "")


def _is_cjk_or_fullwidth(ch: str) -> bool:
    if not ch:
        return False
    cp = ord(ch)
    return (
        0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0x3000 <= cp <= 0x303F or 0xFF00 <= cp <= 0xFFEF
    )


def _join_text_smart(left: str, right: str) -> str:
    """CJK 感知折行拼接：中文/全角之间绝不误插空格，仅在两端均为 ASCII 字母/数字时补空格。"""
    l_s = left.rstrip()
    r_s = right.lstrip()
    if not l_s:
        return r_s
    if not r_s:
        return l_s
    end_ch = l_s[-1]
    start_ch = r_s[0]
    if end_ch.isascii() and end_ch.isalnum() and start_ch.isascii() and start_ch.isalnum():
        return l_s + " " + r_s
    if end_ch in (",", ";", ":", ".", ")", "]") and start_ch.isascii() and start_ch.isalnum():
        return l_s + " " + r_s
    return l_s + r_s


def _clean_cell_text(val: Any) -> str:
    """智能清理单元格内多行文本：保留条款/键值真换行，无缝拼接软折行（避免拆断词组或误插空格）。"""
    if val is None:
        return ""
    s = _normalize_cjk_radicals(str(val)).replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    lines = [ln for ln in raw_lines if ln]
    if not lines:
        return ""
    if len(lines) == 1:
        return lines[0]

    merged: list[str] = [lines[0]]
    for ln in lines[1:]:
        prev = merged[-1]
        # 以下情况保留真实段落换行：
        # 1) 下一行以显式序号/条号/字段标签开头；
        # 2) 上一行以完整句末标点收尾（。；？！）；
        # 3) 上一行极短且像标题/标签（<= 8 字且以冒号结尾）。
        keep_break = (
            bool(_CELL_NEWLINE_START_RE.match(ln))
            or ln.startswith(("√", "✓", "□", "☐", "☑", "☒", "\uf052", "\uf0a3"))
            or prev.endswith(("。", "；", "？", "！", "?", "!"))
            or (len(prev) <= 10 and prev.endswith(("：", ":")))
        )
        if keep_break:
            merged.append(ln)
        else:
            merged[-1] = _join_text_smart(prev, ln)
    return "\n".join(merged).strip()


def _insert_body_element(doc: Document, el):
    """将 OOXML 元素插入 w:sectPr 之前，确保文档阅读序与下游遍历顺序严格一致。"""
    body = doc._body._body
    sect_pr = body.find(qn("w:sectPr"))
    if sect_pr is not None:
        sect_pr.addprevious(el)
    else:
        body.append(el)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass
class SpanRec:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    bold: bool
    italic: bool = False
    underline: bool = False
    font: str = ""


@dataclass
class LineRec:
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    spans: list[SpanRec]
    avg_size: float
    is_bold: bool
    page_w: float
    page_h: float

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)


@dataclass
class GridCellSpec:
    r0: int
    c0: int
    rowspan: int
    colspan: int
    text: str
    align: Any = None
    nested: Any = None
    refs: Any = None
    corner: Any = None


@dataclass
class TableBlock:
    page: int
    end_page: int
    bbox: tuple[float, float, float, float]
    last_bbox: tuple[float, float, float, float]
    col_edges: list[float]
    nrows: int
    ncols: int
    cells: list[GridCellSpec]
    page_w: float
    page_h: float
    unclipped_cells: int = 0
    demerged_rows: int = 0


@dataclass
class ImageBlock:
    page: int
    bbox: tuple[float, float, float, float]
    xref: int
    width_pt: float
    height_pt: float
    page_w: float


# ---------------------------------------------------------------------------
# 1. 数字 PDF 质量门禁（区分可直解矢量数字 PDF vs 扫描件/加密件）
# ---------------------------------------------------------------------------


def assess_pdf_digital_quality(pdf_path: str) -> dict:
    """评估 PDF 是否为可直解的非扫描件数字 PDF。"""
    import pymupdf

    if not pdf_path or not os.path.isfile(pdf_path):
        return {
            "is_digital": False,
            "reason": "PDF 文件不存在",
            "page_count": 0,
            "avg_chars_per_page": 0.0,
        }
    try:
        pdf = pymupdf.open(pdf_path)
    except Exception as exc:
        return {
            "is_digital": False,
            "reason": f"PDF 文件无法打开或已损坏：{exc}",
            "page_count": 0,
            "avg_chars_per_page": 0.0,
        }

    try:
        if getattr(pdf, "needs_pass", False) or getattr(pdf, "is_encrypted", False):
            return {
                "is_digital": False,
                "reason": "该 PDF 已加密受保护，暂无法直接解析，请解密后重传或转为 Word 后上传",
                "page_count": len(pdf),
                "avg_chars_per_page": 0.0,
            }
        n_pages = len(pdf)
        if n_pages == 0:
            return {
                "is_digital": False,
                "reason": "PDF 为空文档（0 页）",
                "page_count": 0,
                "avg_chars_per_page": 0.0,
            }

        sample_idxs = (
            range(n_pages) if n_pages <= 40 else [round(i * (n_pages - 1) / 39) for i in range(40)]
        )
        total_chars = 0
        text_pages = 0
        scanned_img_pages = 0

        for idx in sample_idxs:
            pg = pdf[idx]
            txt = _norm_ws(pg.get_text("text") or "")
            clen = len(txt)
            total_chars += clen
            if clen >= 40:
                text_pages += 1
            if clen < 40:
                # 检查是否存在覆盖 >= 50% 页面积的大扫描底图
                pw = float(pg.rect.width or 595.0)
                ph = float(pg.rect.height or 842.0)
                p_area = max(pw * ph, 1.0)
                try:
                    infos = pg.get_image_info(xrefs=False) or []
                except Exception:
                    infos = []
                for inf in infos:
                    bb = inf.get("bbox")
                    if bb and len(bb) == 4:
                        ia = max(0.0, float(bb[2]) - float(bb[0])) * max(0.0, float(bb[3]) - float(bb[1]))
                        if ia / p_area >= 0.50:
                            scanned_img_pages += 1
                            break

        sampled = max(len(sample_idxs), 1)
        avg_chars = round(total_chars / sampled, 1)
        text_ratio = round(text_pages / sampled, 3)
        scan_ratio = round(scanned_img_pages / sampled, 3)

        is_digital = True
        reason = "ok"
        if avg_chars < _MIN_DIGITAL_AVG_CHARS:
            is_digital = False
            reason = f"该 PDF 文字层不足（平均每页仅 {avg_chars:.0f} 个可提取字符），请核对原件或先进行 OCR"
        elif text_ratio < _MIN_DIGITAL_TEXT_PAGE_RATIO and scan_ratio >= _MAX_SCANNED_IMAGE_PAGE_RATIO:
            is_digital = False
            reason = (
                f"检测到该 PDF 含大量扫描图片页（可提取文本页仅占 {text_ratio * 100:.0f}%），请先进行 OCR"
            )

        return {
            "is_digital": is_digital,
            "reason": reason,
            "page_count": n_pages,
            "sampled_pages": sampled,
            "avg_chars_per_page": avg_chars,
            "text_page_ratio": text_ratio,
            "scanned_image_page_ratio": scan_ratio,
        }
    finally:
        pdf.close()


# ---------------------------------------------------------------------------
# 2. 全局统计：页眉页脚、正文字号、跨页重复水印图片 xref
# ---------------------------------------------------------------------------


def _detect_running_bands_and_watermarks(pdf) -> tuple[set[str], set[str], float, set[int]]:
    """一次抽样扫描同时识别：重复页眉/页脚文本、中位正文字号、以及重复 Logo/水印图片 xref。"""
    n_pages = len(pdf)
    top_counts: Counter = Counter()
    bot_counts: Counter = Counter()
    body_sizes: list[float] = []
    img_xref_pages: Counter = Counter()

    sample_pages = range(n_pages) if n_pages <= 120 else list(range(0, n_pages, max(1, n_pages // 100)))
    for idx in sample_pages:
        page = pdf[idx]
        H = float(page.rect.height or 842.0)
        d = page.get_text("dict")
        seen_top = set()
        seen_bot = set()
        for blk in d.get("blocks", []):
            if blk.get("type") != 0:
                continue
            for ln in blk.get("lines", []):
                bx0, by0, bx1, by1 = ln["bbox"]
                txt = _normalize_cjk_radicals(
                    "".join(sp.get("text", "") for sp in ln.get("spans", []))
                ).strip()
                if not txt:
                    continue
                norm = _norm_ws(txt)
                if by1 < H * 0.095:
                    seen_top.add(norm)
                elif by0 > H * 0.905:
                    seen_bot.add(norm)
                else:
                    for sp in ln.get("spans", []):
                        st = (sp.get("text") or "").strip()
                        if len(st) >= 2:
                            body_sizes.append(round(float(sp.get("size") or 10.5), 1))
        for t in seen_top:
            top_counts[t] += 1
        for b in seen_bot:
            bot_counts[b] += 1

        try:
            seen_xrefs = {int(im[0]) for im in (page.get_images(full=False) or []) if im and im[0]}
            for xr in seen_xrefs:
                img_xref_pages[xr] += 1
        except Exception:
            pass

    thresh = max(3, int(len(sample_pages) * 0.25))
    headers = {k for k, v in top_counts.items() if v >= thresh}
    footers = {k for k, v in bot_counts.items() if v >= thresh}
    watermark_xrefs = {xr for xr, cnt in img_xref_pages.items() if cnt >= thresh}
    med_size = statistics.median(body_sizes) if body_sizes else 10.5
    return headers, footers, med_size, watermark_xrefs


# ---------------------------------------------------------------------------
# 3. 矢量下划线提取与单次消费式注入（先合并同行再注入，杜绝重复下划线）
# ---------------------------------------------------------------------------


def _extract_underline_segments(
    page, table_bboxes: list[tuple[float, float, float, float]]
) -> list[tuple[float, float, float]]:
    """提取表格外部的水平矢量下划线线段 (x0, x1, y)。"""
    H = float(page.rect.height or 842.0)
    W = float(page.rect.width or 595.0)
    segs: list[tuple[float, float, float]] = []
    try:
        drawings = page.get_drawings()
    except Exception:
        return segs
    if len(drawings) > 5000:
        return segs

    def _in_table(x0: float, x1: float, y: float) -> bool:
        cx = (x0 + x1) * 0.5
        for tx0, ty0, tx1, ty1 in table_bboxes:
            if tx0 - 3.0 <= cx <= tx1 + 3.0 and ty0 - 3.0 <= y <= ty1 + 3.0:
                return True
        return False

    for dr in drawings:
        rect = dr.get("rect")
        if rect is None:
            continue
        x0, y0, x1, y1 = float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)
        w = x1 - x0
        h = y1 - y0
        if w >= 4.0 and h <= 2.6:
            y = (y0 + y1) * 0.5
            if w > W * 0.80 and (y < H * 0.12 or y > H * 0.88):
                continue
            if not _in_table(x0, x1, y):
                segs.append((x0, x1, y))
        else:
            for it in dr.get("items", []):
                if it and it[0] == "l":
                    p1, p2 = it[1], it[2]
                    if abs(p1.y - p2.y) <= 1.2 and abs(p2.x - p1.x) >= 4.0:
                        lx0, lx1 = min(float(p1.x), float(p2.x)), max(float(p1.x), float(p2.x))
                        ly = (float(p1.y) + float(p2.y)) * 0.5
                        if (lx1 - lx0) > W * 0.80 and (ly < H * 0.12 or ly > H * 0.88):
                            continue
                        if not _in_table(lx0, lx1, ly):
                            segs.append((lx0, lx1, ly))

    return formfields.merged([(x, r, y) for x, r, y in segs if 0 <= y <= H and x < W and r > 0])


def _project_rules(lines, segments, audit, pno):
    """Assign each rule once. A rule over empty character positions represents a field.
    A rule over ink changes style only. Never derive labels from surrounding wording."""
    from dataclasses import replace

    by_line = {}
    for x, r, y in segments:
        best = []
        for i, line in enumerate(lines):
            if not line.y0 + 2 <= y <= line.y1 + 4.8:
                continue
            if x > line.x1 + max(60, 5 * line.avg_size) or r < line.x0 - max(60, 5 * line.avg_size):
                continue
            target = statistics.median(
                [s._baseline for s in line.spans if hasattr(s, "_baseline")] or [line.y1 - 2]
            )
            best.append((abs(target + line.avg_size * 0.125 - y), i))
        if best:
            by_line.setdefault(min(best)[1], []).append((x, r, y))
        elif r - x >= 12:
            audit.append(dict(kind="unassigned_rule", page=pno, bbox=[x, y, r, y]))
    count = 0
    for i, rules in by_line.items():
        line = lines[i]
        atoms = []
        for sp in line.spans:
            coords = getattr(sp, "_coords", [])
            if len(coords) != len(sp.text):
                widths = [0.5 if c.isascii() else 1 for c in sp.text]
                step = (sp.x1 - sp.x0) / max(1, sum(widths))
                pos = sp.x0
                coords = []
                for width in widths:
                    coords.append((pos, pos + step * width))
                    pos += step * width
            for ch, (x, r) in zip(sp.text, coords):
                atoms.append([x, r, ch, sp, False, False])
        additions = []
        for x, r, y in rules:
            ink = []
            for atom in atoms:
                a, b, c, s, _, _ = atom
                if x - 0.25 <= (a + b) * 0.5 <= r + 0.25:
                    if c.isspace():
                        atom[-1] = True
                    else:
                        atom[-2] = True
                        ink.append((a, b))
            if r - x < 12 and not ink and (not any(abs(z[1] - x) < 1.5 and z[2] in "：:" for z in atoms)):
                for atom in atoms:
                    if x - 0.25 <= (atom[0] + atom[1]) * 0.5 <= r + 0.25:
                        atom[-2:] = [False, False]
                continue
            left = x
            for a, b in sorted(ink) + [(r, r)]:
                numeric_padding = (
                    ink
                    and a == r
                    and a - left <= 0.75 * line.avg_size
                    and any(atom[2].isdigit() and abs(atom[1] - left) < 0.4 for atom in atoms)
                )
                if (
                    not numeric_padding
                    and a - left >= min(5.0, 0.45 * line.avg_size)
                    and (not ink or a - left >= 0.43 * line.avg_size)
                ):
                    n = max(1, min(44, round((a - left) / max(line.avg_size * 0.54, 4))))
                    additions.append(
                        SpanRec("_" * n, left, line.y0, a, line.y1, line.avg_size, False, underline=True)
                    )
                    count += 1
                left = max(left, b)
            audit.append(dict(kind="underline", page=pno, bbox=[x, y, r, y], ink=bool(ink)))
        out = []
        prev = None
        for a, b, c, s, u, drop in atoms:
            if drop:
                prev = None
                continue
            # Keep untouched runs intact. Split at exact glyph gaps for partial rules.
            if out and prev == (id(s), u) and not any(out[-1].x1 - 1 <= z.x0 < a for z in additions):
                out[-1].text += c
                out[-1].x1 = b
            else:
                out.append(replace(s, text=c, x0=a, x1=b, underline=u or s.underline))
            prev = (id(s), u)
        if out or additions:
            line.spans = sorted(out + additions, key=lambda z: z.x0)
            line.x0 = min(z.x0 for z in line.spans)
            line.x1 = max(z.x1 for z in line.spans)
    return count


# ---------------------------------------------------------------------------
# 4. 窄表头物理去裁剪微算子（移植自 pdf_truth_repair.py，零词典物理反演）
# ---------------------------------------------------------------------------


def _recover_clipped_header_cells(page, tab, max_rows: int = 3) -> list[list[str | None]]:
    """基于原版 PDF 未裁剪 texttrace + 首行缩进物理位移反演，还原窄表头被 PDF W n 裁剪掉的字符。"""
    n_rows = min(max_rows, len(tab.rows))
    if n_rows <= 0:
        return []
    hy0 = float(tab.bbox[1]) - 4.0
    hy1 = float(tab.rows[n_rows - 1].bbox[3]) + 4.0

    # 构建表头区域可见字符坐标索引（2.5pt 容差）
    vis_by_char: dict[str, list[tuple[float, float]]] = {}
    try:
        raw_blocks = page.get_text("rawdict").get("blocks") or ()
    except Exception:
        return []
    for blk in raw_blocks:
        if blk.get("type") != 0:
            continue
        bb = blk.get("bbox")
        if bb and (float(bb[3]) < hy0 - 6.0 or float(bb[1]) > hy1 + 6.0):
            continue
        for ln in blk.get("lines") or ():
            for sp in ln.get("spans") or ():
                for ch in sp.get("chars") or ():
                    c = ch.get("c", "")
                    if c.strip():
                        cb = ch["bbox"]
                        vis_by_char.setdefault(c, []).append(
                            ((float(cb[0]) + float(cb[2])) * 0.5, (float(cb[1]) + float(cb[3])) * 0.5)
                        )

    def _is_char_visible(ch_char: str, mx: float, my: float) -> bool:
        pts = vis_by_char.get(ch_char)
        if not pts:
            return False
        return any(abs(mx - vx) <= 2.5 and abs(my - vy) <= 2.5 for vx, vy in pts)

    items = []
    seen_trace = set()
    try:
        traces = page.get_texttrace()
    except Exception:
        return []
    for h in traces:
        if h.get("type", 0) != 0 or h.get("opacity", 1) < 0.95:
            continue
        bx0, by0, bx1, by1 = (float(v) for v in h["bbox"])
        if not (hy0 <= by0 <= hy1 or hy0 <= by1 <= hy1):
            continue
        txt = "".join(chr(c[0]) for c in h.get("chars") or () if c[0] > 32)
        if not txt:
            continue
        dedupe_key = (txt, round(bx0, 1), round(by0, 1))
        if dedupe_key in seen_trace:
            continue
        seen_trace.add(dedupe_key)
        sz = float(h.get("size") or 10.5)
        first_c_info = next((c for c in h.get("chars") or () if c[0] > 32), None)
        if first_c_info is not None and len(first_c_info) >= 4:
            cb = first_c_info[3]
            fmx, fmy = (float(cb[0]) + float(cb[2])) * 0.5, (float(cb[1]) + float(cb[3])) * 0.5
        else:
            fmx, fmy = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
        is_clipped = not _is_char_visible(txt[0], fmx, fmy)
        items.append(
            {
                "text": _normalize_cjk_radicals(txt),
                "bbox": (bx0, by0, bx1, by1),
                "size": sz,
                "clipped": is_clipped,
            }
        )

    # 若表头区域根本没有被裁剪字符，直接返回空，保持零开销与零扰动
    if not any(it["clipped"] for it in items):
        return []

    cells = []
    for ri in range(n_rows):
        for ci, cb in enumerate(tab.rows[ri].cells):
            if cb is not None:
                cells.append((ri, ci, tuple(float(v) for v in cb)))
    cell_map = {(ri, ci): cb for ri, ci, cb in cells}

    def _find_cell_at(mx: float, my: float):
        for ri, ci, (x0, y0, x1, y1) in cells:
            if x0 - 1.0 <= mx <= x1 + 1.0 and y0 - 2.0 <= my <= y1 + 2.0:
                return (ri, ci)
        return None

    assigned: list[tuple[int, int] | None] = [None] * len(items)
    detected_indents: list[float] = []
    for i in range(len(items) - 1, -1, -1):
        it = items[i]
        bx0, by0, bx1, by1 = it["bbox"]
        mx, my = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
        sz = it["size"]
        linked_cell = None
        if i + 1 < len(items):
            nxt = items[i + 1]
            nx0, ny0, nx1, ny1 = nxt["bbox"]
            dy = ny0 - by0
            dx = bx0 - nx0
            same_size = abs(sz - nxt["size"]) <= 1.5
            if same_size and (0.7 * sz <= dy <= 2.8 * sz) and (0.8 * sz <= dx <= 2.8 * sz):
                nxt_cell = assigned[i + 1] or _find_cell_at((nx0 + nx1) * 0.5, (ny0 + ny1) * 0.5)
                cur_cell = _find_cell_at(mx, my)
                if nxt_cell is not None and (it["clipped"] or cur_cell != nxt_cell):
                    nx_cb = cell_map[nxt_cell]
                    if (
                        nx_cb[0] - 2.0 <= (mx - dx) <= nx_cb[2] + 2.0
                        and nx_cb[1] - 4.0 <= my <= nx_cb[3] + 4.0
                    ):
                        linked_cell = nxt_cell
                        detected_indents.append(dx)
            elif (
                same_size
                and (it["clipped"] or _find_cell_at(mx, my) is None)
                and (0.7 * sz <= dy <= 2.8 * sz)
                and abs(dx) <= 2.0
            ):
                if assigned[i + 1] is not None:
                    linked_cell = assigned[i + 1]

        if linked_cell is not None:
            assigned[i] = linked_cell
        elif not it["clipped"]:
            assigned[i] = _find_cell_at(mx, my)

    med_indent = statistics.median(detected_indents) if detected_indents else None

    # 若单字母变量（如公式行 m、n）因首行缩进整体右移一格，导致右邻格被前一个未裁剪变量占住，
    # 先识别连续右移链（左邻同物理行格为空，且有被裁剪变量欲左移进入当前格），整体左移回真格。
    if med_indent is not None:
        occ_pre: dict[tuple[int, int], list[int]] = {}
        for idx_i, cell_key in enumerate(assigned):
            if cell_key is not None:
                occ_pre.setdefault(cell_key, []).append(idx_i)
        unassigned_wants: set[tuple[int, int]] = set()
        for idx_i, it in enumerate(items):
            if assigned[idx_i] is not None:
                continue
            bx0, by0, bx1, by1 = it["bbox"]
            st = _find_cell_at((bx0 + bx1) * 0.5 - med_indent, (by0 + by1) * 0.5)
            if st is not None:
                unassigned_wants.add(st)
        for idx_i, it in enumerate(items):
            ck = assigned[idx_i]
            if ck is None or it["clipped"] or not _PURE_ASCII_VAR_RE.match(it["text"]):
                continue
            if ck in unassigned_wants and len(occ_pre.get(ck, [])) == 1:
                bx0, by0, bx1, by1 = it["bbox"]
                left_c = _find_cell_at((bx0 + bx1) * 0.5 - med_indent, (by0 + by1) * 0.5)
                if left_c is not None and left_c[0] == ck[0] and left_c != ck and left_c not in occ_pre:
                    assigned[idx_i] = left_c
                    occ_pre.pop(ck, None)
                    occ_pre[left_c] = [idx_i]

    populated_cells = {c for c in assigned if c is not None}
    for i, it in enumerate(items):
        if assigned[i] is not None:
            continue
        bx0, by0, bx1, by1 = it["bbox"]
        mx, my = (bx0 + bx1) * 0.5, (by0 + by1) * 0.5
        shift = med_indent if med_indent is not None else (it["size"] * 2.0)
        shifted_target = _find_cell_at(mx - shift, my)
        orig_target = _find_cell_at(mx, my)
        if shifted_target is not None and shifted_target not in populated_cells:
            assigned[i] = shifted_target
            populated_cells.add(shifted_target)
        elif (
            _PURE_ASCII_VAR_RE.match(it["text"])
            and shifted_target is not None
            and orig_target is not None
            and shifted_target[0] != orig_target[0]
        ):
            # 单字母公式变量绝不落入跨多行竖向合并表头格
            assigned[i] = shifted_target
        else:
            assigned[i] = orig_target

    if med_indent is not None:
        occ: dict[tuple[int, int], list[int]] = {}
        for idx_i, cell_key in enumerate(assigned):
            if cell_key is not None:
                occ.setdefault(cell_key, []).append(idx_i)
        for cell_key, idxs in list(occ.items()):
            if len(idxs) == 2:
                i_a, i_b = idxs[0], idxs[1]
                t_a, t_b = items[i_a]["text"], items[i_b]["text"]
                if _PURE_ASCII_VAR_RE.match(t_a) and _PURE_ASCII_VAR_RE.match(t_b):
                    if not items[i_a]["clipped"] and items[i_b]["clipped"]:
                        bx0, by0, bx1, by1 = items[i_a]["bbox"]
                        left_cell = _find_cell_at((bx0 + bx1) * 0.5 - med_indent, (by0 + by1) * 0.5)
                        if left_cell is not None and left_cell != cell_key and left_cell not in occ:
                            assigned[i_a] = left_cell
                            occ[left_cell] = [i_a]
                            occ[cell_key] = [i_b]

    grid: list[list[str | None]] = [
        [None if cb is None else "" for cb in tab.rows[ri].cells] for ri in range(n_rows)
    ]
    buckets: dict[tuple[int, int], list[str]] = {}
    for it, cell_key in zip(items, assigned):
        if cell_key is None:
            continue
        buckets.setdefault(cell_key, []).append(it["text"])
    for (ri, ci), parts in buckets.items():
        grid[ri][ci] = "".join(parts)
    return grid


# ---------------------------------------------------------------------------
# 5. 表格提取：去裁剪 + 隐线表伪合并拆解 + 文字守恒 gridSpan/vMerge
# ---------------------------------------------------------------------------


def _collect_table_line_bboxes(
    page_dict: dict, tb_bbox: tuple[float, float, float, float]
) -> list[tuple[float, float, float, float, str]]:
    """从页面 dict 中抽取落在表格 bbox 内的非空文本行 bbox，供隐线表伪合并检测使用。"""
    tx0, ty0, tx1, ty1 = tb_bbox
    out = []
    for blk in page_dict.get("blocks", ()):
        if blk.get("type") != 0:
            continue
        bb = blk.get("bbox")
        if bb and (
            float(bb[2]) < tx0 - 4.0
            or float(bb[0]) > tx1 + 4.0
            or float(bb[3]) < ty0 - 4.0
            or float(bb[1]) > ty1 + 4.0
        ):
            continue
        for ln in blk.get("lines", ()):
            lx0, ly0, lx1, ly1 = (float(v) for v in ln["bbox"])
            cx = (lx0 + lx1) * 0.5
            cy = (ly0 + ly1) * 0.5
            if tx0 - 3.0 <= cx <= tx1 + 3.0 and ty0 - 3.0 <= cy <= ty1 + 3.0:
                txt = "".join(sp.get("text", "") for sp in ln.get("spans", ())).strip()
                if txt:
                    out.append((lx0, ly0, lx1, ly1, txt))
    return out


def _detect_borderless_interior_rows(
    row_objs,
    col_edges: list[float],
    nrows: int,
    ncols: int,
    tbl_lines: list[tuple[float, float, float, float, str]],
) -> set[tuple[int, int]]:
    """识别隐线/三线风格数据表中的伪水平合并单元格 (r_idx, c_idx)。

    纯几何不变量（零词典）：
    当表头清晰划分出 >= 4 列，但有 >= 3 行且 >= 40% 的数据行在同一起始列 c_idx 出现
    一直拉到最右边界 ncols 的宽框（且右侧其余列为 None），同时这些行里实际文本完全落在
    第 c_idx 列宽度之内（未跨入 c_idx+1 且未在宽框中居中），还需检查每列都有独立表头文字和边界。
    只有满足这些证据时才拆回独立列，防止把键值表的通栏输入框切碎。
    """
    if ncols < 4 or nrows < 4:
        return set()

    # 统计每个起始列 c_idx 出现“右拉到底”伪宽格的候选数据行
    cands_by_col: dict[int, list[int]] = {}
    body_rows = nrows - 1
    for r_idx in range(1, nrows):
        c_list = row_objs[r_idx].cells
        rb = row_objs[r_idx].bbox
        ry0, ry1 = float(rb[1]), float(rb[3])
        for c_idx in range(min(len(c_list), ncols - 2)):
            cb = c_list[c_idx]
            if cb is None:
                continue
            # 检查该单元格是否右拉到表最右端且其后至少 2 列均为 None
            if float(cb[2]) < col_edges[-2] + 4.0:
                continue
            rest_all_none = all(
                (c_idx + dc >= len(c_list) or c_list[c_idx + dc] is None) for dc in range(1, ncols - c_idx)
            )
            if not rest_all_none:
                continue
            # 检查该单元格内实际文字是否只落在第 c_idx 列以内且未跨框居中
            col_right = col_edges[c_idx + 1]
            span_w = float(cb[2]) - float(cb[0])
            in_cell_lines = [
                (lx0, lx1)
                for lx0, ly0, lx1, ly1, _t in tbl_lines
                if (ly0 + ly1) * 0.5 >= ry0 - 2.0
                and (ly0 + ly1) * 0.5 <= ry1 + 2.0
                and lx0 >= float(cb[0]) - 3.0
                and lx1 <= float(cb[2]) + 3.0
            ]
            if not in_cell_lines:
                # 纯空行也算隐线数据行候选
                cands_by_col.setdefault(c_idx, []).append(r_idx)
                continue
            max_lx1 = max(lx1 for _, lx1 in in_cell_lines)
            min_lx0 = min(lx0 for lx0, _ in in_cell_lines)
            left_gap = min_lx0 - float(cb[0])
            right_gap = float(cb[2]) - max_lx1
            is_centered_across_span = (
                left_gap > 24.0 and right_gap > 24.0 and abs(left_gap - right_gap) <= span_w * 0.12
            )
            if max_lx1 <= col_right + 8.0 and not is_centered_across_span:
                cands_by_col.setdefault(c_idx, []).append(r_idx)

    demerge: set[tuple[int, int]] = set()
    for c_idx, r_list in cands_by_col.items():
        head = row_objs[0].cells

        def is_header(j):
            if j >= len(head) or not head[j]:
                return False
            x, y, r, b = map(float, head[j])
            return (
                abs(x - col_edges[j]) < 3
                and abs(r - col_edges[j + 1]) < 3
                and any(
                    t.strip() and x <= (u + w) / 2 < r and y <= (v + z) / 2 < b
                    for u, v, w, z, t in tbl_lines
                )
            )

        if not all(is_header(j) for j in range(c_idx, ncols)):
            continue
        if len(r_list) >= 3 and len(r_list) >= max(3, int(body_rows * 0.40)):
            for r_idx in r_list:
                demerge.add((r_idx, c_idx))
    return demerge


def _recover_outer_edge(mat, rows, edges, page_dict, audit, pno):
    """Word sometimes draws the final glyph astride the *outside* table rule.
    Accept only a measured glyph and a unique left anchor inside that exact cell."""
    edge = edges[-1]
    for block in page_dict.get("blocks", ()):
        for line in block.get("lines", ()):
            chars = [c for s in line["spans"] for c in s.get("chars", ()) if c["c"].strip()]
            if len(chars) < 4 or line["bbox"][0] >= edge - 10:
                continue
            ch = chars[-1]
            x, y, r, b = ch["bbox"]
            if not (
                x < edge < (x + r) / 2
                and 0 < r - edge <= min(12, r - x)
                and chars[-2]["bbox"][2] <= edge + 0.5
            ):
                continue
            tail = _normalize_cjk_radicals(ch["c"])
            anchor = _normalize_cjk_radicals("".join(c["c"] for c in chars[-15:-1]))
            for i, row in enumerate(rows):
                rect = row.cells[-1]
                if not rect or abs(rect[2] - edge) > 1 or not rect[1] < (y + b) / 2 < rect[3]:
                    continue
                text = mat[i][-1]
                compact = _norm_ws(text)
                if compact.count(anchor) != 1 or anchor + tail in compact:
                    continue
                inds = [j for j, c in enumerate(text) if not c.isspace()]
                pos = inds[compact.index(anchor) + len(anchor) - 1] + 1
                mat[i][-1] = text[:pos] + tail + text[pos:]
                if audit is not None:
                    audit.append(
                        dict(
                            kind="edge_glyph",
                            page=pno,
                            bbox=ch["bbox"],
                            row=i + 1,
                            col=len(mat[i]),
                            before=anchor,
                            after=anchor + tail,
                        )
                    )
                break


def _restore_left_boundary(mat, rows, edges, page_dict, audit, pno):
    """要求表头与至少两行的独立序号在同一边界，避免拆分正常名称。"""
    edge = edges[1]
    if not 14 <= edge - edges[0] <= 46 or len(rows) < 3 or len(edges) < 4:
        return
    candidates = []
    for block in page_dict.get("blocks", []):
        for line in block.get("lines", []):
            text = "".join(sp["text"] for sp in line["spans"]).strip()
            x, y, r, b = line["bbox"]
            # A digit touching the rule can begin a fraction of a glyph before it.
            # Keep the independent-line, first-column and sequence checks below.
            if (
                len(text) != 1
                or not 5 < r - x < 20
                or not (abs(x - edge) <= 1.8 or x < edge <= (x + (r - x) * 0.32))
            ):
                continue
            for i, row in enumerate(rows):
                box = row.cells[0]
                if box and box[1] < (y + b) / 2 < box[3] and row.cells[1] and mat[i][1].count(text) == 1:
                    candidates.append((i, text, line["bbox"]))
                    break
    digits = "一二三四五六七八九十"
    serials = [
        (i, t, box)
        for i, t, box in candidates
        if i and not mat[i][0] and t in digits + "123456789" and len(mat[i][1]) > 1
    ]
    if len(serials) < 2 or len(set(i for i, t, b in serials)) != len(serials):
        return
    nums = [int(t) if t.isdigit() else digits.index(t) + 1 for i, t, b in serials]
    if nums != list(range(1, len(nums) + 1)):
        return
    if _norm_ws(mat[0][0]) == "号" and any(i == 0 and t == "序" for i, t, b in candidates):
        serials.insert(0, next(c for c in candidates if c[:2] == (0, "序")))
    elif _norm_ws(mat[0][0]) != "序号":
        return
    for i, t, box in serials:
        before = mat[i][:2]
        mat[i][0] = t + mat[i][0]
        mat[i][1] = mat[i][1].replace(t, "", 1).strip()
        if audit is not None:
            audit.append(dict(kind="cell", page=pno, bbox=box, before=before, after=mat[i][:2], row=i))


def _normalize_continuation(prev, nxt, audit):
    """只有页边、列边界和连续行号均吻合时才去除狭窄的空尾列。"""
    if not (
        nxt.page == prev.end_page + 1
        and nxt.ncols == prev.ncols + 1
        and prev.ncols >= 3
        and prev.last_bbox[3] > 0.76 * prev.page_h
        and nxt.bbox[1] < 0.24 * nxt.page_h
        and 0 < nxt.col_edges[-1] - nxt.col_edges[-2] < 9
        and max(abs(x - y) for x, y in zip(prev.col_edges, nxt.col_edges)) < 3.0
    ):
        return
    j = nxt.ncols - 1
    if any((c.c0 == j and c.text.strip()) or c.c0 < j < c.c0 + c.colspan for c in nxt.cells):
        return
    last = _norm_ws(_table_row_texts(prev, prev.nrows - 1)[0])
    first = _norm_ws(_table_row_texts(nxt, 0)[0])
    if not (last.isdecimal() and first.isdecimal() and int(first) == int(last) + 1):
        return
    audit.append(
        dict(kind="continuation", page=nxt.page, bbox=nxt.bbox, before=nxt.ncols, after=j, rows=nxt.nrows)
    )
    nxt.cells = [c for c in nxt.cells if c.c0 != j]
    nxt.ncols = j
    nxt.col_edges.pop()
    nxt.bbox = nxt.last_bbox = (*nxt.bbox[:2], nxt.col_edges[-1], nxt.bbox[3])


def _owned_edge_text(tables, ln, page, audit):
    """边界外的短字须与相同行及边缘单元格内容重合，才能判定重复。"""
    x, y, r, b = ln["bbox"]
    st = "".join(sp["text"] for sp in ln["spans"]).strip()
    if not 0 < len(st) <= 2:
        return False
    for tb in tables:
        right = tb.bbox[2]
        if not (
            tb.bbox[1] <= (y + b) / 2 <= tb.bbox[3]
            and x <= right + 0.5
            and right < (x + r) / 2 <= right + 6
        ):
            continue
        for cell in tb.cells:
            if cell.c0 + cell.colspan != tb.ncols or st not in _norm_ws(cell.text):
                continue
            bands = getattr(tb, "_row_bands", [])
            if bands and bands[cell.r0][0] <= (y + b) / 2 <= bands[cell.r0 + cell.rowspan - 1][1]:
                audit.append(
                    dict(kind="owned", page=page, bbox=ln["bbox"], before=st, after=cell.text, row=cell.r0)
                )
                return True
    return False


def _clipped_grid_lines(page, drawings):
    """Clip real vertical strokes to the paper edge, only with matching horizontal endpoints."""
    width, height = page.rect.width, page.rect.height
    rects = [d["rect"] for d in drawings if "rect" in d]
    rules = [r for r in rects if r.height < 1.6 and r.width >= width * 0.55]
    edges = []
    for r in rects:
        if r.width > 1.6 or r.height < 15 or not (0 <= r.y0 < r.y1 <= height):
            continue
        x = (r.x0 + r.x1) / 2
        if not (-1.5 <= x <= 0.1 or width - 0.1 <= x <= width + 1.5):
            continue
        edge = 0.0 if x < width / 2 else width
        if all(
            any(abs(h.y0 - y) < 2 and h.x0 - 2 <= edge <= h.x1 + 2 for h in rules) for y in (r.y0, r.y1)
        ):
            edges.append(((edge, r.y0), (edge, r.y1)))
    return edges


def _edge_retry(page, drawings, tabs, pno, audit):
    edges = _clipped_grid_lines(page, drawings)
    if not tabs or not edges:
        return tabs
    try:
        candidates = boundary.ruled_tables(
            page, horizontal_strategy="lines_strict", add_lines=edges
        ).tables
    except (TypeError, ValueError, RuntimeError):
        return tabs
    result = []
    for old in tabs:
        x, y, r, b = old.bbox
        new = old
        for alt in candidates:
            ax, ay, ar, ab = alt.bbox
            if (
                abs(ay - y) > 1.5
                or abs(ab - b) > 1.5
                or ax > x + 0.5
                or ar < r - 0.5
                or alt.row_count != old.row_count
                or not 0 < alt.col_count - old.col_count <= 2
            ):
                continue
            sides = [(ax, x)] if ax < x - 1 else []
            if ar > r + 1:
                sides.append((r, ar))
            if len(sides) != alt.col_count - old.col_count:
                continue
            words = page.get_text("words")
            if not all(
                any(
                    left <= (w[0] + w[2]) / 2 <= h and y < (w[1] + w[3]) / 2 < b and w[4].strip()
                    for w in words
                )
                for left, h in sides
            ):
                continue
            if not all(abs(a.bbox[1] - z.bbox[1]) <= 1.5 for a, z in zip(alt.rows, old.rows)):
                continue
            new = alt
            audit.append(
                dict(
                    kind="edge_grid",
                    page=pno,
                    before=[str(old.col_count) + " 列"],
                    after=[str(new.col_count) + " 列"],
                    bbox=list(alt.bbox),
                )
            )
            break
        result.append(new)
    return result


def _blank_grid_continuation(page, tab):
    """Require a matching closed, empty grid at the top of the next page."""
    if (
        tab.row_count != 1
        or tab.col_count < 3
        or tab.bbox[1] < page.rect.height * 0.72
        or page.number + 1 >= len(page.parent)
        or not all(tab.rows[0].cells)
    ):
        return None
    cells = tab.rows[0].cells
    edges = [c[0] for c in cells] + [cells[-1][2]]
    nxt = page.parent[page.number + 1]
    if abs(nxt.rect.width - page.rect.width) > 2:
        return None
    lines = [
        d["rect"] for d in nxt.get_drawings() if "rect" in d and 0 < d["rect"].y0 < nxt.rect.height * 0.23
    ]
    horizontals = sorted(
        {
            line.y0
            for line in lines
            if line.height < 1.2 and abs(line.x0 - edges[0]) < 2 and abs(line.x1 - edges[-1]) < 2
        }
    )
    for y, b in zip(horizontals, horizontals[1:]):
        if not 8 < b - y < 80:
            continue
        verticals = sorted(
            {
                round(line.x0, 1)
                for line in lines
                if line.width < 1.2 and abs(line.y0 - y) < 2 and abs(line.y1 - b) < 2
            }
        )
        if len(verticals) != len(edges) or any(abs(x - r) > 1.5 for x, r in zip(verticals, edges)):
            continue
        bounds = (edges[0], y, edges[-1], b)
        if not nxt.get_text("text", clip=bounds).strip() and not any(
            img["bbox"][1] < b
            and img["bbox"][3] > y
            and img["bbox"][0] < edges[-1]
            and img["bbox"][2] > edges[0]
            for img in nxt.get_image_info()
        ):
            return bounds
    return None


def _child_parts(text, child):
    """Split only an exact, unique and complete row-major copy of the nested table."""
    joined = "".join(_norm_ws(c.text) for c in child.cells)
    compact = _norm_ws(text)
    if len(joined) < 12 or compact.count(joined) != 1:
        return None
    pos = compact.index(joined)
    offsets = [i for i, ch in enumerate(text) if not ch.isspace()]
    if len(compact) != len(offsets):
        return None
    return text[: offsets[pos]].rstrip(), text[offsets[pos + len(joined) - 1] + 1 :].lstrip()


def _nested_projection(text, child, page_dict):
    # PDF reading order mixes left/right cells of wrapped rows. Use physical glyphs
    # inside the child, a unique contiguous parent run, and complete token counts.
    if _child_parts(text, child):
        return text
    if not page_dict:
        return None
    left, top, right, bottom = child.bbox
    chars = [
        c
        for block in page_dict["blocks"]
        for line in block.get("lines", [])
        for span in line["spans"]
        for c in span.get("chars", [])
        if left <= (c["bbox"][0] + c["bbox"][2]) / 2 <= right
        and top <= (c["bbox"][1] + c["bbox"][3]) / 2 <= bottom
    ]
    source = _norm_ws(_normalize_cjk_radicals("".join(c["c"] for c in chars)))
    order = "".join(_norm_ws(c.text) for c in child.cells)
    n = len(order)
    if n < 12 or len(source) != n or Counter(source) != Counter(order):
        return None
    compact = _norm_ws(text)
    required = Counter(order)
    offsets = [j for j, c in enumerate(text) if not c.isspace()]
    windows = [i for i in range(len(compact) - n + 1) if Counter(compact[i : i + n]) == required]
    if len(windows) != 1:
        return None
    i = windows[0]
    return (
        text[: offsets[i]]
        + "\n"
        + "\n".join(c.text for c in child.cells)
        + "\n"
        + text[offsets[i + n - 1] + 1 :]
    )


def _nest_owned_tables(tables, audit, page_dict=None):
    """Require both geometry and text evidence before removing a duplicate top-level block."""
    if len(tables) < 2:
        return tables
    nested = set()
    for child in tables:
        if child.nrows < 2 or child.ncols < 2 or child.page != child.end_page:
            continue
        x, y, r, b = child.bbox
        owners = []
        for parent in tables:
            if parent is child or parent.page != child.page:
                continue
            for c in parent.cells:
                cb = getattr(parent, "_boxes", {}).get((c.r0, c.c0))
                if not cb or c.nested or c.rowspan != 1:
                    continue
                if (
                    cb[0] + 1 < x
                    and cb[1] - 1 <= y
                    and cb[2] - 1 > r
                    and cb[3] + 1 >= b
                    and (y > cb[1] + 1 or b < cb[3] - 1)
                ):
                    rewritten = _nested_projection(c.text, child, page_dict)
                    if rewritten is not None:
                        owners.append((c, rewritten))
        if len(owners) == 1:
            owner, rewritten = owners[0]
            if rewritten != owner.text:
                audit.append(
                    dict(
                        kind="nested_order",
                        page=child.page,
                        bbox=child.bbox,
                        before=owner.text,
                        after=rewritten,
                    )
                )
                owner.text = rewritten
                if owner.refs:
                    owner.refs[0]["text"] = rewritten
            owner.nested = child
            nested.add(id(child))
            audit.append(
                dict(
                    kind="nested_table",
                    page=child.page,
                    bbox=child.bbox,
                    rows=child.nrows,
                    cols=child.ncols,
                    row=owner.r0 + 1,
                    col=owner.c0 + 1,
                )
            )
    return [t for t in tables if id(t) not in nested]


def _roman_toc_folio(norm, cx, y, width, height, leader_count):
    """A Roman numeral inside text or a table alone is not enough evidence."""
    return (
        leader_count >= 4
        and y > height * 0.87
        and abs(cx - width / 2) < 0.05 * width
        and bool(re.fullmatch(r"(?:第[IVXLCDM]{1,9}页|[IVXLCDM]{1,9})", norm))
    )


def _numbered_row_continuation(prev, nxt, header, first, start_row):
    """Continue an unnumbered fragment between two consecutive, explicitly numbered rows."""
    if not (
        start_row == 1
        and len(header) == 3
        and nxt.nrows >= 3
        and all(header)
        and len(set(header)) == 3
        and prev.last_bbox[3] > prev.page_h * 0.80
        and nxt.bbox[1] < nxt.page_h * 0.17
        and not first[0]
        and first[1]
        and all(c.rowspan == c.colspan == 1 for c in nxt.cells if c.r0 == start_row)
    ):
        return False
    last = _table_row_texts(prev, prev.nrows - 1)
    following = _table_row_texts(nxt, start_row + 1)
    if not (
        last[1]
        and last[2]
        and following[1]
        and following[2]
        and not last[1].rstrip().endswith(_END_PUNCT)
        and not (first[2] and last[2].rstrip().endswith(_END_PUNCT))
        and not any(re.search(r"\d", v) for v in first[1:])
        and len(first[1]) <= 32
    ):
        return False
    cols = [re.fullmatch(r"((?:\d{1,9}\.)*)(\d{1,9})", _norm_ws(r[0])) for r in (last, following)]
    return all(cols) and cols[0][1] == cols[1][1] and int(cols[0][2]) + 1 == int(cols[1][2])


def _landscape_folios(pdf):
    """A portrait run can have isolated landscape inserts at a different footer height."""
    valid = {}
    for page in pdf:
        w, h = page.rect.width, page.rect.height
        candidates = []
        for x, y, r, b, text, *_ in page.get_text("blocks"):
            if y < h * 0.835 or abs((x + r - w) / 2) > 0.075 * w or b - y > 20:
                continue
            m = re.fullmatch(r"第([1-9]\d{0,3})页", _norm_ws(text))
            if m:
                candidates.append((int(m[1]), round(y / h, 2), w > h))
        if len(candidates) == 1:
            valid[page.number + 1] = candidates[0]
    result = set()
    for p, (num, y, wide) in valid.items():
        if not wide:
            continue
        if any(
            all(q in valid and valid[q][0] - q == num - p for q in range(s, s + 3))
            for s in (p - 2, p - 1, p)
        ):
            result.add((p, num, y))
    return result


def _extract_table_block(
    page, tab, pno: int, page_dict: dict, audit=None, prev=None, votes=None
) -> TableBlock | None:
    """表格提取器：窄表头物理去裁剪 + 隐线表伪合并拆解 + 文字守恒 gridSpan/vMerge。"""
    mat = tab.extract()
    if not mat:
        return None
    nrows = len(mat)
    ncols = max((len(r) for r in mat), default=0)
    tail = _blank_grid_continuation(page, tab) if nrows == 1 and ncols >= 3 and all(mat[0]) else None
    if votes:
        boundary.strip_folios(page, tab, mat, votes, audit)
    single = nrows == 1 and boundary.single_tail(prev, tab, pno, mat, page.rect.height)
    if single:
        audit.append(dict(kind="single_tail", page=pno, bbox=tab.bbox))
    if (nrows < 2 and tail is None and not single) or ncols < 2:
        return None

    clean_mat = [[_clean_cell_text(c) for c in (r + [None] * (ncols - len(r)))] for r in mat]
    non_empty_cells = sum(1 for r in clean_mat for c in r if c)
    if non_empty_cells == 0:
        return None

    row_objs = tab.rows
    if not row_objs or len(row_objs) != nrows:
        return None

    col_x0s: list[list[float]] = [[] for _ in range(ncols)]
    col_x1s: list[list[float]] = [[] for _ in range(ncols)]
    row_y0s: list[float] = []
    row_y1s: list[float] = []

    for r_idx, r_obj in enumerate(row_objs):
        rb = r_obj.bbox
        row_y0s.append(float(rb[1]))
        row_y1s.append(float(rb[3]))
        c_list = r_obj.cells
        for c_idx in range(min(len(c_list), ncols)):
            cb = c_list[c_idx]
            if cb is not None:
                col_x0s[c_idx].append(float(cb[0]))
                if c_idx == ncols - 1 or (c_idx + 1 < len(c_list) and c_list[c_idx + 1] is not None):
                    col_x1s[c_idx].append(float(cb[2]))

    tb = tuple(float(v) for v in tab.bbox)
    col_edges = [tb[0]]
    for c_idx in range(ncols):
        if col_x1s[c_idx]:
            right = statistics.median(col_x1s[c_idx])
        elif c_idx + 1 < ncols and col_x0s[c_idx + 1]:
            right = statistics.median(col_x0s[c_idx + 1])
        else:
            right = tb[0] + (tb[2] - tb[0]) * (c_idx + 1) / ncols
        right = max(right, col_edges[-1] + 4.0)
        col_edges.append(right)
    col_edges[-1] = max(col_edges[-1], tb[2])

    # 升级 1：窄表头物理去裁剪（避免相邻窄列串字）
    unclipped_count = 0
    min_col_w = min(col_edges[i + 1] - col_edges[i] for i in range(ncols))
    if ncols >= 5 or min_col_w <= 52.0:
        unclipped_grid = _recover_clipped_header_cells(page, tab, max_rows=min(3, nrows))
        if unclipped_grid:
            orig_row_norms = [
                [_norm_ws(clean_mat[ri][ci]) for ci in range(ncols)]
                for ri in range(min(len(unclipped_grid), nrows))
            ]
            rec_row_norms = [
                [
                    _norm_ws(_clean_cell_text(unclipped_grid[ri][ci])) if unclipped_grid[ri][ci] else ""
                    for ci in range(ncols)
                ]
                for ri in range(min(len(unclipped_grid), nrows))
            ]
            for ri in range(min(len(unclipped_grid), nrows)):
                row_rec_chars = set("".join(rec_row_norms[ri]))
                for ci in range(min(len(unclipped_grid[ri]), ncols)):
                    rec = unclipped_grid[ri][ci]
                    if not rec:
                        continue
                    rec_clean = _clean_cell_text(rec)
                    orig_n = orig_row_norms[ri][ci]
                    rec_n = rec_row_norms[ri][ci]
                    if not rec_n or rec_n == orig_n:
                        continue
                    # 严格安全护栏 1：还原文本包含原可见尾串（或填补了原空被裁单字格）且不过度膨胀
                    is_safe = (not orig_n and len(rec_n) <= 8) or (
                        orig_n in rec_n and len(rec_n) <= len(orig_n) + 8
                    )
                    # 护栏 2：允许恢复夹在中间的被裁单字
                    if not is_safe and orig_n and len(rec_n) <= len(orig_n) + 6:
                        it_rec = iter(rec_n)
                        if all(ch in it_rec for ch in orig_n):
                            is_safe = True
                    # 护栏 3：相邻窄列跨边界串字纠偏（如 find_tables 把“含税|不含税”串成“不税|含 不含税”）
                    if not is_safe and orig_n and len(rec_n) <= max(len(orig_n), 4) + 6:
                        # 原串存在多余字来自相邻列串入，且本行还原后字符集覆盖原串所有字、且本格还原串与原串有字符交集
                        overlap = sum(1 for ch in orig_n if ch in rec_n)
                        if (
                            overlap >= max(1, len(orig_n) // 2)
                            and set(orig_n).issubset(row_rec_chars)
                            and len(rec_n) <= 12
                        ):
                            is_safe = True
                    # 护栏 4：单字母公式变量右移链纠偏（如原表 c14 空、c15='m'，还原后 c14='m'、c15='n'）
                    if (
                        not is_safe
                        and _PURE_ASCII_VAR_RE.match(orig_n)
                        and _PURE_ASCII_VAR_RE.match(rec_n)
                        and ci > 0
                        and rec_row_norms[ri][ci - 1] == orig_n
                    ):
                        is_safe = True
                    if is_safe:
                        if audit is not None:
                            audit.append(
                                dict(
                                    kind="trace_header",
                                    page=pno,
                                    row=ri + 1,
                                    col=ci + 1,
                                    bbox=row_objs[ri].cells[ci] or tb,
                                    before=clean_mat[ri][ci],
                                    after=rec_clean,
                                )
                            )
                        clean_mat[ri][ci] = rec_clean
                        unclipped_count += 1

    formfields.clip_rules(page_dict, row_objs, clean_mat, audit, pno)

    _recover_outer_edge(clean_mat, row_objs, col_edges, page_dict, audit, pno)
    _restore_left_boundary(clean_mat, row_objs, col_edges, page_dict, audit, pno)
    # 升级 2：隐线数据表伪水平合并检测
    tbl_lines = _collect_table_line_bboxes(page_dict, tb)
    demerge_cells = _detect_borderless_interior_rows(row_objs, col_edges, nrows, ncols, tbl_lines)

    occupied = [[False] * ncols for _ in range(nrows)]
    cells_out: list[GridCellSpec] = []

    for r_idx in range(nrows):
        c_list = row_objs[r_idx].cells
        for c_idx in range(ncols):
            if occupied[r_idx][c_idx]:
                continue
            cb = c_list[c_idx] if c_idx < len(c_list) else None
            txt = clean_mat[r_idx][c_idx]
            if cb is None:
                occupied[r_idx][c_idx] = True
                cells_out.append(GridCellSpec(r_idx, c_idx, 1, 1, txt))
                continue

            if (r_idx, c_idx) in demerge_cells:
                colspan = 1
            else:
                colspan = 1
                while c_idx + colspan < ncols:
                    if occupied[r_idx][c_idx + colspan]:
                        break
                    next_mid = (col_edges[c_idx + colspan] + col_edges[c_idx + colspan + 1]) * 0.5
                    if float(cb[2]) <= next_mid:
                        break
                    nxt_txt = clean_mat[r_idx][c_idx + colspan]
                    next_cb = c_list[c_idx + colspan] if (c_idx + colspan) < len(c_list) else None
                    if nxt_txt and nxt_txt != txt:
                        break
                    if next_cb is None or abs(float(next_cb[0]) - float(cb[0])) < 2.5:
                        colspan += 1
                    else:
                        break

            rowspan = 1
            while r_idx + rowspan < nrows:
                next_ry_mid = (row_y0s[r_idx + rowspan] + row_y1s[r_idx + rowspan]) * 0.5
                if float(cb[3]) <= next_ry_mid:
                    break
                below_cells = row_objs[r_idx + rowspan].cells
                safe = True
                for dc in range(colspan):
                    if occupied[r_idx + rowspan][c_idx + dc]:
                        safe = False
                        break
                    b_txt = clean_mat[r_idx + rowspan][c_idx + dc]
                    if b_txt and b_txt != txt:
                        safe = False
                        break
                    b_cb = below_cells[c_idx + dc] if (c_idx + dc) < len(below_cells) else None
                    if dc == 0 and b_cb is not None and abs(float(b_cb[1]) - float(cb[1])) >= 2.5:
                        safe = False
                        break
                if safe:
                    rowspan += 1
                else:
                    break

            for dr in range(rowspan):
                for dc in range(colspan):
                    occupied[r_idx + dr][c_idx + dc] = True
            cells_out.append(GridCellSpec(r_idx, c_idx, rowspan, colspan, txt))

    if tail:
        cells_out.extend(GridCellSpec(1, i, 1, 1, "") for i in range(ncols))
        nrows += 1
        if audit is not None:
            audit.append(
                dict(
                    kind="blank_continuation",
                    page=pno,
                    before=["跨页表头"],
                    after=[f"{ncols} 列，次页空行"],
                    bbox=list(tb),
                    tail=list(tail),
                )
            )
    return TableBlock(
        page=pno,
        end_page=pno + int(bool(tail)),
        bbox=tb,
        last_bbox=tail or tb,
        col_edges=col_edges,
        nrows=nrows,
        ncols=ncols,
        cells=cells_out,
        page_w=float(page.rect.width or 595.0),
        page_h=float(page.rect.height or 842.0),
        unclipped_cells=unclipped_count,
        demerged_rows=len(demerge_cells),
    )


def _table_row_texts(tb: TableBlock, r_idx: int) -> list[str]:
    row = [""] * tb.ncols
    for c in tb.cells:
        if c.r0 == r_idx:
            row[c.c0] = c.text
    return row


def _can_stitch_tables(prev: TableBlock, nxt: TableBlock) -> bool:
    if prev.ncols < 2 or nxt.page != prev.end_page + 1:
        return False
    if prev.ncols != nxt.ncols:
        return False
    # Alignment alone is insufficient: even unrelated tables share page margins.
    if prev.last_bbox[3] < prev.page_h * 0.73 or nxt.bbox[1] > nxt.page_h * 0.26:
        return False
    if len(prev.col_edges) != len(nxt.col_edges):
        return False
    diffs = [abs(a - b) for a, b in zip(prev.col_edges, nxt.col_edges)]
    if not diffs or max(diffs) > 20 or statistics.mean(diffs) > 12:
        return False
    header = [_norm_ws(x) for x in _table_row_texts(prev, 0)]
    first = [_norm_ws(x) for x in _table_row_texts(nxt, 0)]
    if header == first and sum(map(bool, header)) >= 2 and not first[0].isdecimal():
        return True
    # Without a repeated header, require a continuing sequence or an
    # incomplete first row. Keep two different filled header rows separate.
    last = [_norm_ws(x) for x in _table_row_texts(prev, prev.nrows - 1)]
    if first[0].isdecimal() and last[0].isdecimal():
        return len(first[0]) < 12 and len(last[0]) < 12 and int(first[0]) == int(last[0]) + 1
    return (
        not first[0]
        and any(first[1:])
        and bool(last[0])
        and prev.last_bbox[3] > prev.page_h * 0.80
        and nxt.bbox[1] < nxt.page_h * 0.2
        and all(not v or last[i] and not last[i].endswith(_END_PUNCT) for i, v in enumerate(first))
    )


def _stitch_table_into(prev: TableBlock, nxt: TableBlock, audit=None):
    """跨页续表拼接：去重复表头，并将跨页拆断的高单元格续写内容智能归并到上页末行。"""
    active_header = 0
    prev_hdr = [_norm_ws(x) for x in _table_row_texts(prev, active_header)]
    nxt_r0 = [_norm_ws(x) for x in _table_row_texts(nxt, 0)]

    start_row = 0
    if nxt.nrows >= 1 and any(prev_hdr) and prev_hdr == nxt_r0:
        start_row = 1
        for c in nxt.cells:
            if c.r0 == 0:
                top = next((z for z in prev.cells if z.r0 == active_header and z.c0 == c.c0), None)
                if top and c.refs:
                    top.refs = (top.refs or []) + [{**ref, "repeat": True} for ref in c.refs]

    if boundary.carry_spans(prev, nxt, start_row, audit):
        start_row += 1
    elif start_row < nxt.nrows and prev.ncols >= 2:
        first_data = _table_row_texts(nxt, start_row)
        key_cols = 2 if prev.ncols == 3 else 1
        split_name = _numbered_row_continuation(prev, nxt, prev_hdr, first_data, start_row)
        if (
            prev.ncols == 3
            and start_row == 1
            and not first_data[0]
            and first_data[1]
            and not first_data[2]
            and any(c.r0 == start_row and c.c0 == 1 and c.colspan == 2 for c in nxt.cells)
            and any(
                c.r0 == prev.nrows - 1
                and c.c0 == 1
                and c.colspan == 2
                and c.text
                and (
                    not c.text.endswith(("。", "；"))
                    or boundary.numbered_continuation(c.text, first_data[1])
                )
                for c in prev.cells
            )
        ):
            key_cols = 1
        if split_name:
            key_cols = 1
        if all(not _norm_ws(first_data[c]) for c in range(key_cols)) and any(
            _norm_ws(first_data[c]) for c in range(key_cols, prev.ncols)
        ):
            last_r = prev.nrows - 1
            last_row_map = {}
            for cell in prev.cells:
                if cell.r0 <= last_r < cell.r0 + cell.rowspan:
                    last_row_map[cell.c0] = cell
            nxt_row_cells = [c for c in nxt.cells if c.r0 == start_row and c.rowspan == 1]
            if (
                nxt_row_cells
                and all(c.rowspan == 1 for c in nxt.cells if c.r0 == start_row)
                and all(
                    c.c0 in last_row_map
                    and last_row_map[c.c0].colspan == c.colspan
                    and not (c.nested and last_row_map[c.c0].nested)
                    for c in nxt_row_cells
                    if c.text
                )
            ):
                for c in nxt_row_cells:
                    if c.text:
                        target = last_row_map[c.c0]
                        target.nested = target.nested or c.nested
                        target.refs = (target.refs or []) + (c.refs or [])
                        if split_name and audit is not None:
                            audit.append(
                                dict(
                                    kind="numbered_row_continuation",
                                    page=nxt.page,
                                    bbox=nxt.bbox,
                                    before=[target.text, c.text],
                                    after=_join_text_smart(target.text, c.text),
                                )
                            )
                        if not target.text:
                            target.text = c.text
                        elif bool(_CELL_NEWLINE_START_RE.match(c.text)) or target.text.endswith(
                            ("。", "；", "？", "！")
                        ):
                            target.text = target.text + "\n" + c.text
                        else:
                            target.text = _join_text_smart(target.text, c.text)
                if audit is not None:
                    audit.append(
                        dict(
                            kind="join_cells",
                            page=nxt.page,
                            bbox=nxt.bbox,
                            before=first_data,
                            after=_table_row_texts(prev, last_r),
                        )
                    )
                start_row += 1

    if audit is not None and any(prev_hdr) and prev_hdr == nxt_r0:
        audit.append(dict(kind="repeat_header", page=nxt.page, bbox=nxt.bbox, labels=nxt_r0))
    row_offset = prev.nrows - start_row
    for c in nxt.cells:
        if c.r0 < start_row:
            continue
        prev.cells.append(
            GridCellSpec(
                r0=c.r0 + row_offset,
                c0=c.c0,
                rowspan=c.rowspan,
                colspan=c.colspan,
                text=c.text,
                align=c.align,
                nested=c.nested,
                refs=c.refs,
            )
        )
    prev.nrows += nxt.nrows - start_row
    prev.end_page = nxt.end_page
    prev.last_bbox = nxt.last_bbox
    prev.unclipped_cells += nxt.unclipped_cells
    prev.demerged_rows += nxt.demerged_rows


def _emit_table_ooxml(doc: Document, tb: TableBlock, *, inner_width=None):
    """直接构建标准 OOXML <w:tbl>（含 tblGrid、gridSpan、vMerge、宽表紧凑版式、表头重复与完整细框线）。"""
    # 针对多列宽表（如 12~20 列）采用紧凑边距与自适应字号，防止竖排拉伸与文字压叠
    inferred = getattr(tb, "_stream", False)
    is_ultra_wide = tb.ncols >= 12
    is_wide = tb.ncols >= 8
    tbl_total_dxa = 9600 if is_wide else 9000
    cell_pad_lr = 32 if is_ultra_wide else (55 if is_wide else 90)
    cell_pad_tb = 28 if is_ultra_wide else (40 if is_wide else 55)
    font_half_pt = (
        "15" if tb.ncols >= 14 else ("17" if tb.ncols >= 10 else ("18" if tb.ncols >= 7 else "20"))
    )

    if inner_width:
        tbl_total_dxa = inner_width
        font_half_pt = str(min(int(font_half_pt), 17))
        cell_pad_lr = 35
        cell_pad_tb = 20
    tbl_el = OxmlElement("w:tbl")
    tbl_pr = parse_xml(
        f"<w:tblPr {nsdecls('w')}>"
        f'<w:tblW w:w="{tbl_total_dxa}" w:type="dxa"/>'
        '<w:jc w:val="center"/>'
        '<w:tblLayout w:type="fixed"/>'
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        '<w:insideV w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
        "</w:tblBorders>"
        "<w:tblCellMar>"
        f'<w:top w:w="{cell_pad_tb}" w:type="dxa"/>'
        f'<w:left w:w="{cell_pad_lr}" w:type="dxa"/>'
        f'<w:bottom w:w="{cell_pad_tb}" w:type="dxa"/>'
        f'<w:right w:w="{cell_pad_lr}" w:type="dxa"/>'
        "</w:tblCellMar>"
        "</w:tblPr>"
    )
    if inferred:
        for side in tbl_pr.find(qn("w:tblBorders")):
            if side.tag not in (qn("w:top"), qn("w:bottom")):
                side.set(qn("w:val"), "nil")
        tbl_total_dxa = round(
            (doc.sections[-1].page_width - doc.sections[-1].left_margin - doc.sections[-1].right_margin)
            / 635
        )
    tbl_el.append(tbl_pr)

    raw_widths = [max(10.0, tb.col_edges[i + 1] - tb.col_edges[i]) for i in range(tb.ncols)]
    if inferred:
        # Leave room for minus signs, parentheses and currency glyphs.
        min_width = [
            max(
                [len(c.text) for c in tb.cells if c.c0 == i and not any(ch.isalpha() for ch in c.text)]
                + [0]
            )
            * (4.4 if tb.ncols >= 6 else 5.2)
            + 10
            for i in range(1, tb.ncols)
        ]
        available = tbl_total_dxa / 20
        if sum(min_width) < available * 0.78:
            scale = available / sum(raw_widths)
            values = [max(w * scale, least) for w, least in zip(raw_widths[1:], min_width)]
            if sum(values) < available * 0.8:
                raw_widths = [available - sum(values), *values]
    tot_w = sum(raw_widths) or 1.0
    min_col_dxa = 260 if is_ultra_wide else 360
    col_dxa = [max(min_col_dxa, int(round(w / tot_w * tbl_total_dxa))) for w in raw_widths]
    # 归一化总宽，确保所有列宽之和精确等于 tbl_total_dxa（防止超出页面右边界）
    cur_sum = sum(col_dxa) or 1
    if cur_sum != tbl_total_dxa:
        col_dxa = [max(min_col_dxa, int(round(w * tbl_total_dxa / cur_sum))) for w in col_dxa]
        delta_w = tbl_total_dxa - sum(col_dxa)
        if delta_w != 0:
            widest_i = max(range(len(col_dxa)), key=lambda i: col_dxa[i])
            col_dxa[widest_i] = max(min_col_dxa, col_dxa[widest_i] + delta_w)
    tbl_grid = OxmlElement("w:tblGrid")
    for w in col_dxa:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        tbl_grid.append(gc)
    tbl_el.append(tbl_grid)

    grid: list[list[Any]] = [[None] * tb.ncols for _ in range(tb.nrows)]
    max_hdr_rspan = 1
    for c in tb.cells:
        if c.r0 >= tb.nrows or c.c0 >= tb.ncols:
            continue
        r_end = min(tb.nrows, c.r0 + c.rowspan)
        c_end = min(tb.ncols, c.c0 + c.colspan)
        real_cspan = c_end - c.c0
        real_rspan = r_end - c.r0
        if c.r0 == 0 and real_rspan > max_hdr_rspan and real_rspan <= 3:
            max_hdr_rspan = real_rspan
        grid[c.r0][c.c0] = ("anchor", c, real_rspan, real_cspan)
        for dc in range(1, real_cspan):
            grid[c.r0][c.c0 + dc] = ("hskip",)
        for dr in range(1, real_rspan):
            grid[c.r0 + dr][c.c0] = ("vcont", real_cspan)
            for dc in range(1, real_cspan):
                grid[c.r0 + dr][c.c0 + dc] = ("hskip",)

    repeat_header = getattr(tb, "_stream_header", False) or boundary.repeatable(tb)
    for r_idx in range(tb.nrows):
        tr = OxmlElement("w:tr")
        tr_pr = OxmlElement("w:trPr")
        # An oversized row cannot be forced to fit a single page. LibreOffice
        # may otherwise drop the rows immediately before a long review cell.
        if not any(
            c.r0 == r_idx and (len(c.text) >= 350 or c.text.count("\n") >= 9 or c.nested) for c in tb.cells
        ):
            tr_pr.append(OxmlElement("w:cantSplit"))
        for c in tb.cells:
            if c.corner and c.r0 <= r_idx < c.r0 + c.rowspan:
                h = OxmlElement("w:trHeight")
                h.set(qn("w:val"), str(20 * (44 if c.rowspan > 1 else 40)))
                h.set(qn("w:hRule"), "atLeast")
                tr_pr.append(h)
        is_hdr_row = r_idx < max_hdr_rspan
        if is_hdr_row and repeat_header:
            tr_pr.append(OxmlElement("w:tblHeader"))
        tr.append(tr_pr)
        for c_idx in range(tb.ncols):
            slot = grid[r_idx][c_idx]
            if slot is not None and slot[0] == "hskip":
                continue
            tc = OxmlElement("w:tc")
            tc_pr = OxmlElement("w:tcPr")

            if slot is None:
                cspan = 1
                w_dxa = col_dxa[c_idx]
                txt = ""
                vmerge = None
            elif slot[0] == "vcont":
                cspan = slot[1]
                w_dxa = sum(col_dxa[c_idx : c_idx + cspan])
                txt = ""
                vmerge = "continue"
            else:
                _, cell_obj, rspan, cspan = slot
                w_dxa = sum(col_dxa[c_idx : c_idx + cspan])
                txt = cell_obj.text
                vmerge = "restart" if rspan > 1 else None

            tc_w = OxmlElement("w:tcW")
            tc_w.set(qn("w:w"), str(w_dxa))
            tc_w.set(qn("w:type"), "dxa")
            tc_pr.append(tc_w)
            if cspan > 1:
                gs = OxmlElement("w:gridSpan")
                gs.set(qn("w:val"), str(cspan))
                tc_pr.append(gs)
            if vmerge == "restart":
                vm = OxmlElement("w:vMerge")
                vm.set(qn("w:val"), "restart")
                tc_pr.append(vm)
            elif vmerge == "continue":
                vm = OxmlElement("w:vMerge")
                tc_pr.append(vm)
            v_align = OxmlElement("w:vAlign")
            v_align.set(qn("w:val"), "center")
            tc_pr.append(v_align)
            tc.append(tc_pr)

            lines = [ln for ln in (txt or "").split("\n") if ln.strip()] or [""]
            nested = slot[1].nested if slot and slot[0] == "anchor" else None
            if slot and slot[0] == "anchor" and slot[1].corner:
                formfields.diagonal(tc, slot[1].corner, w_dxa)
                tr.append(tc)
                continue
            if nested:
                pieces = _child_parts(txt, nested)
                if pieces is None:
                    raise ValueError("Nested table lost its unique text position")
                left, right = pieces
                lines = (
                    [s for s in left.splitlines() if s.strip()]
                    + [None]
                    + ([s for s in right.splitlines() if s.strip()] or [""])
                )
            center_cell = is_hdr_row or (len(_norm_ws(txt)) <= 10 and len(lines) <= 2)
            for ln in lines:
                if ln is None:
                    tc.append(
                        _emit_table_ooxml(doc, nested, inner_width=max(600, w_dxa - 2 * cell_pad_lr - 55))
                    )
                    continue
                p = OxmlElement("w:p")
                p_pr = OxmlElement("w:pPr")
                sp = OxmlElement("w:spacing")
                sp.set(qn("w:before"), "0")
                sp.set(qn("w:after"), "0")
                sp.set(qn("w:line"), "200" if is_ultra_wide else "240")
                sp.set(qn("w:lineRule"), "auto")
                p_pr.append(sp)
                # Keep short row labels whole, and avoid a lone first or last
                # line in a long cell when a row is allowed to straddle pages.
                if len(ln.strip()) >= 70:
                    p_pr.insert(0, OxmlElement("w:widowControl"))
                elif 7 <= len(ln.strip()) <= 18 and tb.ncols <= 4 and not is_hdr_row:
                    p_pr.insert(0, OxmlElement("w:keepLines"))
                if (
                    nested
                    and len(lines) > 1
                    and lines.index(ln) + 1 < len(lines)
                    and lines[lines.index(ln) + 1] is None
                ):
                    p_pr.insert(0, OxmlElement("w:keepNext"))
                if inferred or center_cell:
                    jc = OxmlElement("w:jc")
                    jc.set(qn("w:val"), ("right" if c_idx else "left") if inferred else "center")
                    p_pr.append(jc)
                p.append(p_pr)

                r = OxmlElement("w:r")
                r_pr = OxmlElement("w:rPr")
                sz_el = OxmlElement("w:sz")
                sz_el.set(qn("w:val"), font_half_pt)
                sz_cs = OxmlElement("w:szCs")
                sz_cs.set(qn("w:val"), font_half_pt)
                r_pr.append(sz_el)
                r_pr.append(sz_cs)
                r.append(r_pr)
                t = OxmlElement("w:t")
                if ln.startswith(" ") or ln.endswith(" "):
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t.text = _xml_safe(ln)
                r.append(t)
                p.append(r)
                tc.append(p)
            tr.append(tc)
        # Keep a compact embedded fee table together with its drawing anchor.
        # Floating diagonals can otherwise disappear in a split parent row.
        if (
            any(c.r0 == r_idx and c.nested for c in tb.cells)
            and sum(len(c.text) for c in tb.cells if c.r0 == r_idx) < 900
            and sum(1 for _ in tr.iter(qn("w:drawing"))) >= 2
            and tr_pr.find(qn("w:cantSplit")) is None
        ):
            tr_pr.insert(0, OxmlElement("w:cantSplit"))
        tbl_el.append(tr)

    if inner_width:
        return tbl_el
    _insert_body_element(doc, tbl_el)
    return tbl_el


# ---------------------------------------------------------------------------
# 6. 非水印实质内容图片提取与原位嵌入
# ---------------------------------------------------------------------------


def _extract_page_content_images(
    page,
    pno: int,
    watermark_xrefs: set[int],
    table_bboxes: list[tuple[float, float, float, float]],
) -> list[ImageBlock]:
    """提取本页正文区域的非水印实质内容图片（跳过重复 Logo、页眉页脚、极小装饰图与全页底图）。"""
    W = float(page.rect.width or 595.0)
    H = float(page.rect.height or 842.0)
    out: list[ImageBlock] = []
    seen_pos = set()
    try:
        infos = page.get_image_info(xrefs=True) or []
    except Exception:
        return out

    for inf in infos:
        xref = int(inf.get("xref") or 0)
        if xref in watermark_xrefs:
            continue
        bb = inf.get("bbox")
        if not bb or len(bb) != 4:
            continue
        x0, y0, x1, y1 = (float(v) for v in bb)
        w = x1 - x0
        h = y1 - y0
        # 过滤极小装饰块与覆盖全页的扫描/水印背景图
        if w < 24.0 or h < 24.0:
            continue
        if w > W * 0.88 and h > H * 0.82:
            continue
        # 过滤完全位于页眉或页脚区域的 Logo
        if y1 < H * 0.095 or y0 > H * 0.905:
            continue
        # 过滤落在已提取表格内部的图片，防止图与表重复
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        if any(
            tx0 - 2.0 <= cx <= tx1 + 2.0 and ty0 - 2.0 <= cy <= ty1 + 2.0
            for tx0, ty0, tx1, ty1 in table_bboxes
        ):
            continue
        pos_key = (xref, round(x0, 0), round(y0, 0))
        if pos_key in seen_pos:
            continue
        seen_pos.add(pos_key)
        out.append(
            ImageBlock(page=pno, bbox=(x0, y0, x1, y1), xref=xref, width_pt=w, height_pt=h, page_w=W)
        )
    return out


def _emit_image_block(doc: Document, pdf, ib: ImageBlock, caption="", labels="") -> bool:
    """Respect the displayed aspect ratio, including masks and transformed images."""
    import pymupdf

    p = doc.add_paragraph()  # preserve model/paragraph alignment even on failure
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.keep_with_next = bool(caption)
    fmt.keep_together = True
    fmt.space_before = Pt(6)
    fmt.space_after = Pt(3)
    fmt.line_spacing = 1.0
    section = doc.sections[-1]
    width = (section.page_width - section.left_margin - section.right_margin) / 12700
    height = (section.page_height - section.top_margin - section.bottom_margin) / 12700
    try:
        page = pdf[ib.page - 1]
        clip = pymupdf.Rect(ib.bbox) * page.rotation_matrix
        clip = clip & page.rect
        scale = min(1, width / clip.width, (height - (105 if caption else 24)) / clip.height)
        zoom = min(3.0, 2400 / max(clip.width, clip.height))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False, annots=False)
        picture = p.add_run().add_picture(
            io.BytesIO(pix.tobytes("png")), width=Pt(clip.width * scale), height=Pt(clip.height * scale)
        )
        if caption:
            picture._inline.docPr.set("title", _xml_safe(caption[:240]))
        if labels:
            picture._inline.docPr.set("descr", _xml_safe(labels[:4096]))
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 7. 对齐、标题层级、软折行重连判定
# ---------------------------------------------------------------------------


def _infer_alignment(line: LineRec, margin_l: float, margin_r: float):
    if getattr(line, "_statement_center", False):
        return WD_ALIGN_PARAGRAPH.CENTER
    if hasattr(line, "_column_band"):
        return WD_ALIGN_PARAGRAPH.LEFT
    content_w = max(margin_r - margin_l, 200.0)
    line_w = line.x1 - line.x0
    if line_w >= content_w * 0.78:
        return WD_ALIGN_PARAGRAPH.LEFT
    left_gap = line.x0 - margin_l
    right_gap = margin_r - line.x1
    if left_gap > 25.0 and right_gap > 25.0 and abs(left_gap - right_gap) <= max(24.0, content_w * 0.08):
        return WD_ALIGN_PARAGRAPH.CENTER
    if left_gap > content_w * 0.35 and right_gap <= 35.0:
        return WD_ALIGN_PARAGRAPH.RIGHT
    return WD_ALIGN_PARAGRAPH.LEFT


def _detect_heading_level(
    text: str,
    avg_size: float,
    is_bold: bool,
    body_size: float,
    align,
    toc_entries: list[tuple[int, str]],
    in_toc_page: bool,
) -> int | None:
    t = text.strip()
    if not t or len(t) > 90:
        return None
    if in_toc_page or _TOC_LEADER_RE.search(t):
        return None
    if t.endswith(("。", "；", "，", ",")):
        return None

    # 强制一级章标题为 Heading 1（不受 PDF 书签深层嵌套误导）
    if _CHAPTER_H1_RE.match(t) and len(t) <= 60:
        if (
            avg_size >= body_size + 0.5
            or is_bold
            or align == WD_ALIGN_PARAGRAPH.CENTER
            or any(_norm_ws(t).startswith(tn) for _, tn in toc_entries)
        ):
            return 1

    t_norm = _norm_ws(t)
    for lvl, toc_norm in toc_entries:
        if t_norm == toc_norm or (
            len(toc_norm) >= 4 and len(t_norm) <= len(toc_norm) + 6 and t_norm.startswith(toc_norm)
        ):
            return lvl

    if (
        _SECTION_H2_RE.match(t)
        and len(t) <= 55
        and (is_bold or avg_size >= body_size + 0.8 or align == WD_ALIGN_PARAGRAPH.CENTER)
    ):
        return 2
    if _SUBSEC_H3_RE.match(t) and len(t) <= 50 and (is_bold or avg_size >= body_size + 0.8):
        return 3
    if (
        align == WD_ALIGN_PARAGRAPH.CENTER
        and len(t) <= 35
        and (avg_size >= body_size + 1.5 or (is_bold and avg_size >= body_size + 0.5))
    ):
        return 2
    return None


def _should_join_lines(
    prev: LineRec,
    nxt: LineRec,
    margin_l: float,
    margin_r: float,
    body_size: float,
    prev_is_heading: bool,
    nxt_is_heading: bool,
) -> bool:
    if getattr(prev, "_column_band", None) is not getattr(nxt, "_column_band", None):
        return False
    if prev_is_heading or nxt_is_heading or getattr(nxt, "_item", False):
        return False
    prev_txt = prev.text.strip()
    nxt_txt = nxt.text.strip()
    if not prev_txt or not nxt_txt:
        return False
    if _TOC_LEADER_RE.search(prev_txt) or _TOC_LEADER_RE.search(nxt_txt):
        return False
    if _infer_alignment(prev, margin_l, margin_r) != WD_ALIGN_PARAGRAPH.LEFT:
        return False
    if _infer_alignment(nxt, margin_l, margin_r) != WD_ALIGN_PARAGRAPH.LEFT:
        return False
    if _NEW_PARA_PREFIX_RE.match(nxt_txt):
        return False
    if nxt.x0 - margin_l >= max(14.0, body_size * 1.35):
        return False
    if prev.page == nxt.page:
        dy = nxt.y0 - prev.y1
        if dy > max(16.0, body_size * 1.65) or dy < -4.0:
            return False
    elif nxt.page == prev.page + 1:
        if prev.y1 < prev.page_h * 0.72 or nxt.y0 > nxt.page_h * 0.22:
            return False
    else:
        return False

    if prev_txt.endswith(_END_PUNCT):
        return False
    right_slack = margin_r - prev.x1
    if right_slack <= max(36.0, body_size * 3.2):
        return True
    return False


# ---------------------------------------------------------------------------
# 8. 核心转换入口：convert_pdf_to_docx
# ---------------------------------------------------------------------------


def convert_pdf_to_docx(
    pdf_path: str,
    out_docx_path: str | None,
    *,
    hints_path: str | None = None,
    report_path: str | None = None,
    check_digital_gate: bool = True,
    model_only: bool = False,
    profile: str = "song",
    features=None,
    verify=False,
) -> dict:
    """将非扫描件数字 PDF 直接几何合成为标准 OOXML restored.docx（原子落盘 + 可读校验）。"""
    import pymupdf

    available = {"tables", "columns", "text"}
    features = available if features is None else set(features)
    if not features <= available:
        raise ValueError("Unknown restore feature")
    if not model_only and not out_docx_path:
        raise ValueError("An output file is required")
    t0 = time.perf_counter()
    if check_digital_gate:
        qual = assess_pdf_digital_quality(pdf_path)
        if not qual["is_digital"]:
            raise PdfDirectIngestError(qual["reason"])
    else:
        qual = {"is_digital": True, "reason": "skipped_gate"}

    pdf = pymupdf.open(pdf_path)
    try:
        n_pages = len(pdf)
        headers, footers, body_size, watermark_xrefs = _detect_running_bands_and_watermarks(pdf)

        # 横版、带附件和插页的页脚可能落在常规页边界之内，按版心与总页数聚类。
        folio_re = re.compile(r"第(\d+)页[/／]共(\d+)页")
        folio_votes = {}
        serial_votes = {}
        bare_votes = {}
        landscape_folios = _landscape_folios(pdf)
        for sample in pdf:
            width, height = sample.rect.width, sample.rect.height
            for x, y, r, b, txt, *_ in sample.get_text("blocks"):
                if y < height * 0.80 or abs((x + r) / 2 - width / 2) > width * 0.1:
                    continue
                if (
                    y >= height * 0.84
                    and b - y < 21
                    and abs((x + r) / 2 - width / 2) < width * 0.045
                    and re.fullmatch(r"[1-9]\d{0,3}", txt.strip())
                ):
                    bare_votes.setdefault(sample.number + 1 - int(txt.strip()), set()).add(
                        sample.number + 1
                    )
                serial = re.fullmatch(r"第(\d+)页", _norm_ws(txt))
                if serial and y > height * 0.86 and int(serial[1]) > 0:
                    p = sample.number + 1
                    serial_votes.setdefault((p - int(serial[1]), round(y / height, 2)), set()).add(p)
                match = folio_re.fullmatch(_norm_ws(txt))
                if match and 0 < int(match[1]) <= int(match[2]):
                    folio_votes.setdefault((match[2], round(y / height, 2)), set()).add(match[1])
        folios = {k for k, nums in folio_votes.items() if len(nums) >= 4}

        serial_pages = {
            (p, p - offset, ypos)
            for (offset, ypos), seq in serial_votes.items()
            for p in seq
            if any(all(i in seq for i in range(start, start + 3)) for start in (p - 2, p - 1, p))
        }
        toc = pdf.get_toc() or []
        toc_map: dict[int, list[tuple[int, str]]] = {}
        for lvl, title, page_no in toc:
            t_clean = _norm_ws(_normalize_cjk_radicals(title))
            if t_clean:
                toc_map.setdefault(page_no, []).append((min(max(int(lvl), 1), 3), t_clean))

        geometries = []
        audit, origin, warnings, sources = [], [], [], []
        raw_items: list[tuple[str, Any]] = []
        all_body_x0s: list[float] = []
        all_body_x1s: list[float] = []
        toc_pages: set[int] = set()
        underlines_injected = 0
        header_footer_stripped = 0
        raw_table_cnt = 0
        unclipped_header_cells = 0
        demerged_table_rows = 0
        radicals_fixed = 0
        images_in_pdf = 0

        for idx in range(n_pages):
            page = pdf[idx]
            pno = idx + 1
            W = float(page.rect.width or 595.0)
            H = float(page.rect.height or 842.0)
            try:
                images_in_pdf += len(page.get_images(full=False) or ())
            except Exception:
                pass

            page_dict = page.get_text(
                "rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
            )
            for blk in page_dict["blocks"]:
                for ln in blk.get("lines", []):
                    for sp in ln["spans"]:
                        sp["text"] = "".join(c["c"] for c in sp["chars"])

            drawings = page.get_drawings()
            geometries.append(formfields.geometry(drawings, W, H, page_dict))
            sources.append(_index_source(page, page_dict, pno, audit))
            # 1) 提取本页真实表格（优先 horizontal_strategy="lines_strict" 防止单元格内底纹色块误切行；
            #    对仅用填充细矩形画边框的 PDF 再用默认 find_tables() 补全非重叠表格）
            page_tables: list[TableBlock] = []
            table_bboxes: list[tuple[float, float, float, float]] = []
            try:
                regions = figures.regions(page, page_dict, drawings)
            except Exception as exc:
                regions = []
                warnings.append(dict(page=pno, reason="figure detection: " + type(exc).__name__))
            figures_by_box = dict(regions)
            try:
                if len(drawings) <= 4500:
                    strict_tabs = boundary.ruled_tables(page, horizontal_strategy="lines_strict")
                    cand_tabs = list(strict_tabs.tables if strict_tabs else ())
                    cand_tabs = _edge_retry(page, drawings, cand_tabs, pno, audit)
                    cand_tabs = boundary.clipped_bottom(page, drawings, cand_tabs, audit)
                    strict_bboxes = [tuple(float(v) for v in t.bbox) for t in cand_tabs]

                    # 补充被 lines_strict 漏掉的“纯填充细矩形边框”表格（仅接纳与已检出表不重叠的新表）
                    def _overlaps_any(bb, existing):
                        x0, y0, x1, y1 = bb
                        area = max((x1 - x0) * (y1 - y0), 1.0)
                        for ex0, ey0, ex1, ey1 in existing:
                            ix = max(0.0, min(x1, ex1) - max(x0, ex0))
                            iy = max(0.0, min(y1, ey1) - max(y0, ey0))
                            if (ix * iy) / area >= 0.25:
                                return True
                        return False

                    default_tabs = boundary.ruled_tables(page)
                    for dt in default_tabs.tables if default_tabs else ():
                        dbb = tuple(float(v) for v in dt.bbox)
                        if not _overlaps_any(dbb, strict_bboxes):
                            cand_tabs.append(dt)
                            strict_bboxes.append(dbb)

                    for tab in cand_tabs:
                        if _overlaps_any(tab.bbox, figures_by_box) or any(
                            figures.contains(box, tab.bbox) for box in figures_by_box
                        ):
                            continue
                        prev = raw_items[-1][1] if raw_items and raw_items[-1][0] == "table" else None
                        tb = _extract_table_block(page, tab, pno, page_dict, audit, prev, bare_votes)
                        if tb is not None:
                            tb._boxes = {
                                (i, j): cb
                                for i, row in enumerate(tab.rows)
                                for j, cb in enumerate(row.cells)
                                if cb
                            }
                            tb._row_bands = [(row.bbox[1], row.bbox[3]) for row in tab.rows]
                            for c in tb.cells:
                                source_page = pno
                                if c.r0 >= len(tb._row_bands):
                                    x, y, r, b = tb.last_bbox
                                    box = [tb.col_edges[c.c0], y, tb.col_edges[c.c0 + c.colspan], b]
                                    source_page = tb.end_page
                                else:
                                    box = [
                                        tb.col_edges[c.c0],
                                        tb._row_bands[c.r0][0],
                                        tb.col_edges[c.c0 + c.colspan],
                                        tb._row_bands[c.r0 + c.rowspan - 1][1],
                                    ]
                                exact = tb._boxes.get((c.r0, c.c0))
                                if exact and abs(exact[0] - box[0]) < 2 and abs(exact[2] - box[2]) < 2:
                                    box = list(exact)
                                c.refs = [dict(page=source_page, bbox=box, text=c.text)]
                            page_tables.append(tb)
                            table_bboxes.append(tb.bbox)
                            raw_table_cnt += 1
                            unclipped_header_cells += tb.unclipped_cells
                            demerged_table_rows += tb.demerged_rows
            except Exception as exc:
                warnings.append(dict(page=pno, reason=type(exc).__name__))

            # 2) 提取表外矢量下划线与非水印内容图片
            occupied = table_bboxes + list(figures_by_box)
            # Some PDF chart frames extend a few points past their visible ink.
            frames = [(x - 6, y - 6, r + 6, b + 6) for x, y, r, b in figures_by_box]
            u_segs = _extract_underline_segments(page, table_bboxes + frames)
            page_images = _extract_page_content_images(page, pno, watermark_xrefs, occupied)
            for box in figures_by_box:
                x, y, r, b = box
                page_images.append(ImageBlock(pno, box, 0, r - x, b - y, W))
                audit.append(dict(kind="figure", page=pno, bbox=box, caption=figures_by_box[box]))
            margins = []

            # 3) 提取表外文本行（含加粗/斜体/字号，严格空间互斥）
            page_lines: list[LineRec] = []
            toc_leader_hits = 0

            for blk in page_dict.get("blocks", ()):
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", ()):
                    bx0, by0, bx1, by1 = (float(v) for v in ln["bbox"])
                    cx = (bx0 + bx1) * 0.5
                    cy = (by0 + by1) * 0.5
                    if any(
                        tx0 - 2.0 <= cx <= tx1 + 2.0 and ty0 - 2.0 <= cy <= ty1 + 2.0
                        for tx0, ty0, tx1, ty1 in table_bboxes
                    ):
                        continue

                    if any(figures.contains(box, ln["bbox"]) for box in figures_by_box):
                        continue
                    if _owned_edge_text(page_tables, ln, pno, audit):
                        continue
                    spans: list[SpanRec] = []
                    for sp in ln.get("spans", ()):
                        raw_st = sp.get("text") or ""
                        st = _normalize_cjk_radicals(raw_st)
                        if st != raw_st:
                            radicals_fixed += 1
                        if not st:
                            continue
                        sx0, sy0, sx1, sy1 = (float(v) for v in sp["bbox"])
                        flags = int(sp.get("flags") or 0)
                        font_name = (sp.get("font") or "").lower()
                        is_bold = bool(flags & 16) or ("bold" in font_name) or ("simhei" in font_name)
                        is_italic = bool(flags & 2) or ("italic" in font_name) or ("oblique" in font_name)
                        spans.append(
                            SpanRec(
                                text=st,
                                x0=sx0,
                                y0=sy0,
                                x1=sx1,
                                y1=sy1,
                                size=float(sp.get("size") or body_size),
                                bold=is_bold,
                                italic=is_italic,
                                font=sp.get("font", ""),
                            )
                        )
                        spans[-1]._coords = [(c["bbox"][0], c["bbox"][2]) for c in sp["chars"]]
                        spans[-1]._baseline = sp["origin"][1]
                    if not spans:
                        continue
                    txt = "".join(s.text for s in spans).strip()
                    if not txt:
                        continue
                    norm = _norm_ws(txt)

                    if (
                        W > H
                        and by0 >= 0.835 * H
                        and abs(cx - W / 2) < 0.075 * W
                        and re.fullmatch(r"第[1-9]\d{0,3}页", norm)
                        and (pno, int(norm[1:-1]), round(by0 / H, 2)) in landscape_folios
                        and max(sp.size for sp in spans) <= body_size + 0.1
                    ):
                        audit.append(
                            dict(
                                kind="footer",
                                page=pno,
                                bbox=ln["bbox"],
                                before=txt,
                                rule="landscape_sequence",
                            )
                        )
                        header_footer_stripped += 1
                        continue
                    if (
                        re.fullmatch(r"[1-9]\d{0,3}", norm)
                        and by0 >= 0.84 * H
                        and abs(cx - W / 2) < W * 0.045
                        and by1 - by0 < 21
                    ):
                        seq = bare_votes.get(pno - int(norm), set())
                        if (
                            len(seq) >= 5
                            and any(all(q in seq for q in range(s, s + 3)) for s in range(pno - 2, pno + 1))
                            and all(bottom < by0 for _, _, _, bottom in table_bboxes)
                        ):
                            audit.append(
                                dict(
                                    kind="footer",
                                    page=pno,
                                    bbox=ln["bbox"],
                                    before=txt,
                                    rule="bare_sequence",
                                )
                            )
                            header_footer_stripped += 1
                            continue
                    folio = folio_re.fullmatch(norm) or folio_re.fullmatch(norm + "页")
                    if (
                        folio
                        and (folio[2], round(by0 / H, 2)) in folios
                        and abs(cx - W / 2) < W * 0.1
                        and 0 < int(folio[1])
                    ):
                        audit.append(dict(kind="footer", page=pno, bbox=ln["bbox"], before=txt))
                        header_footer_stripped += 1
                        continue
                    if (
                        by0 > H * 0.87
                        and abs(cx - W / 2) < 0.12 * W
                        and re.fullmatch(r"第\d+页", norm)
                        and max(sp.size for sp in spans) <= body_size
                        and (
                            norm == f"第{pno}页"
                            or (pno, int(norm[1:-1]), round(by0 / H, 2)) in serial_pages
                        )
                    ):
                        audit.append(dict(kind="footer", page=pno, bbox=ln["bbox"], before=txt))
                        header_footer_stripped += 1
                        continue
                    if by1 < H * 0.095 and (norm in headers or _PAGE_NUM_RE.match(txt)):
                        audit.append(dict(kind="header", page=pno, bbox=ln["bbox"], before=txt))
                        header_footer_stripped += 1
                        continue
                    if by0 > H * 0.905 and (norm in footers or _PAGE_NUM_RE.match(txt)):
                        audit.append(dict(kind="footer", page=pno, bbox=ln["bbox"], before=txt))
                        header_footer_stripped += 1
                        continue

                    if _TOC_LEADER_RE.search(txt):
                        toc_leader_hits += 1

                    sizes = [s.size for s in spans if s.text.strip()]
                    avg_sz = sum(sizes) / len(sizes) if sizes else body_size
                    bold_chars = sum(len(s.text.strip()) for s in spans if s.bold)
                    tot_chars = sum(len(s.text.strip()) for s in spans) or 1
                    lr = LineRec(
                        page=pno,
                        x0=bx0,
                        y0=by0,
                        x1=bx1,
                        y1=by1,
                        spans=spans,
                        avg_size=avg_sz,
                        is_bold=(bold_chars / tot_chars) >= 0.7,
                        page_w=W,
                        page_h=H,
                    )
                    if (
                        abs(ln["dir"][0]) < 0.25
                        and (bx1 < W * 0.10 or bx0 > W * 0.9)
                        and by1 - by0 > 4 * avg_sz
                        and len(txt.strip()) >= 6
                    ):
                        margins.append(lr)
                        continue
                    page_lines.append(lr)
                    if len(txt) >= 12 and not _TOC_LEADER_RE.search(txt):
                        all_body_x0s.append(bx0)
                        all_body_x1s.append(bx1)

            if toc_leader_hits >= 4:
                toc_pages.add(pno)
                for lr in list(page_lines):
                    if _roman_toc_folio(
                        _norm_ws(lr.text), (lr.x0 + lr.x1) * 0.5, lr.y0, W, H, toc_leader_hits
                    ):
                        page_lines.remove(lr)
                        header_footer_stripped += 1
                        audit.append(
                            dict(
                                kind="footer",
                                page=pno,
                                before=lr.text,
                                rule="roman_toc",
                                bbox=[lr.x0, lr.y0, lr.x1, lr.y1],
                            )
                        )

            # 4) 关键修复：先合并同一视觉水平行的所有片段，再统一消费式注入矢量下划线！
            if "tables" in features and not page.rotation and pno not in toc_pages:
                inferred = stream.detect(
                    page_lines, W, H, pno, occupied + [im.bbox for im in page_images], audit
                )
                if inferred:
                    # A financial statement often has horizontal rules under
                    # dates and folios. They are not editable form blanks.
                    if any(t.nrows >= 7 and t.bbox[2] - t.bbox[0] >= W * 0.65 for t in inferred):
                        for line in page_lines:
                            if abs(line.x0 + line.x1 - W) < W * 0.055:
                                line._statement_center = True
                        u_segs = [
                            s
                            for s in u_segs
                            if not any(
                                abs(line.y1 - s[2]) <= 7 and s[0] <= line.x1 and line.x0 <= s[1]
                                for line in page_lines
                            )
                        ]
                    page_tables.extend(inferred)
                    table_bboxes.extend(t.bbox for t in inferred)
                    raw_table_cnt += len(inferred)
                    u_segs = [
                        seg
                        for seg in u_segs
                        if not any(
                            figures.contains(t.bbox, (seg[0], seg[2], seg[1], seg[2])) for t in inferred
                        )
                    ]
            if flow.has_unruled_grid(page_lines):
                warnings.append(dict(page=pno, reason="possible unparsed numeric grid"))
            gutter = flow.column_gutter(page_lines, W)
            local = not gutter and bool(regions)
            if local:
                gutter = flow.local_gutter(page_lines, W, regions)
            start_y = 0
            adaptive = (
                flow.dynamic_gutters(page_lines, W)
                if "columns" in features and pno not in toc_pages
                else ()
            )
            gutters = (
                adaptive
                if adaptive and (not gutter or len(adaptive) > 1)
                else ((gutter,) if gutter else ())
            )
            if gutters:
                start_y = flow.front_matter_end(page_lines, W)
                audit.append(dict(kind="column_order", page=pno, x=gutters[0], gutters=gutters))
            page_lines.sort(key=lambda line: (round(line.y0, 1), line.x0))
            merged_page_lines: list[LineRec] = []
            for lr in page_lines:
                if (
                    merged_page_lines
                    and not (
                        lr.y0 >= start_y and any(merged_page_lines[-1].x1 <= g <= lr.x0 for g in gutters)
                    )
                    and abs(merged_page_lines[-1].y0 - lr.y0) <= 3.0
                    and lr.x0 >= merged_page_lines[-1].x1 - 4.0
                ):
                    prev = merged_page_lines[-1]
                    gap = lr.x0 - prev.x1
                    if gap > max(lr.avg_size * 0.8, 8.0):
                        prev.spans.append(
                            SpanRec("  ", prev.x1, prev.y0, lr.x0, prev.y1, prev.avg_size, False)
                        )
                    prev.spans.extend(lr.spans)
                    prev.x1 = max(prev.x1, lr.x1)
                    prev.y0 = min(prev.y0, lr.y0)
                    prev.y1 = max(prev.y1, lr.y1)
                    prev.is_bold = prev.is_bold and lr.is_bold
                else:
                    merged_page_lines.append(lr)

            # 横版页的页脚可能拆成两个文本行，合并后只检查最末行并交叉核对全书总页数。
            if merged_page_lines and W > H and folios:
                last = merged_page_lines[-1]
                m = folio_re.fullmatch(_norm_ws(last.text))
                if (
                    m
                    and any(m[2] == total for total, _ in folios)
                    and last.y0 > H * 0.70
                    and abs((last.x0 + last.x1) / 2 - W / 2) < W * 0.08
                    and all(bottom < last.y0 for _, _, _, bottom in table_bboxes)
                ):
                    merged_page_lines.pop()
                    audit.append(
                        dict(
                            kind="footer",
                            page=pno,
                            before=last.text,
                            bbox=[last.x0, last.y0, last.x1, last.y1],
                        )
                    )
                    header_footer_stripped += 1

            formfields.standalone(page_dict, u_segs, merged_page_lines, W, H, pno, audit, LineRec, SpanRec)
            underlines_injected += _project_rules(merged_page_lines, u_segs, audit, pno)

            # 5) 按垂直阅读序融合文本行、表格、内容图片
            page_items: list[tuple[float, int, str, Any]] = []
            captions = {}
            for box, cap in regions:
                group = figures.group_caption(merged_page_lines, cap)
                if group:
                    captions[box] = group
                    for line in group:
                        merged_page_lines.remove(line)
            for lr in merged_page_lines:
                page_items.append((lr.y0, 0, "line", lr))
            for tb in _nest_owned_tables(page_tables, audit, page_dict):
                page_items.append((tb.bbox[1], 1, "table", tb))
            for ib in page_images:
                page_items.append((ib.bbox[1], 2, "image", ib))
            page_items.sort(key=lambda x: (x[0], x[1]))
            if gutters:
                stops = (
                    sorted(
                        group[-1].y1
                        for box, group in captions.items()
                        if box[0] >= gutter or box[2] <= gutter
                    )
                    if local and gutter
                    else ()
                )
                page_items = flow.reading_order(page_items, gutters, start=start_y, stops=stops)
            for _, _, kind, obj in page_items:
                raw_items.append((kind, obj))
                if kind == "image" and obj.bbox in captions:
                    raw_items.append(("caption", captions[obj.bbox]))
            raw_items.extend(("margin_note", [line]) for line in margins)

        if all_body_x0s:
            all_body_x0s.sort()
            all_body_x1s.sort()
            margin_l = all_body_x0s[int(len(all_body_x0s) * 0.15)]
            margin_r = all_body_x1s[int(len(all_body_x1s) * 0.90)]
        else:
            margin_l, margin_r = 72.0, 523.0

        # 跨页续表拼接
        stitched_items: list[tuple[str, Any]] = []
        stitched_merges = 0
        for kind, obj in raw_items:
            if kind == "table":
                boundary.note_bridge(stitched_items, obj, audit)
            if kind == "table" and stitched_items and stitched_items[-1][0] == "table":
                prev_tb: TableBlock = stitched_items[-1][1]
                if getattr(prev_tb, "_stream", False) or getattr(obj, "_stream", False):
                    stitched_items.append((kind, obj))
                    continue
                nested_fix.restore(prev_tb, obj, pdf, audit)
                _normalize_continuation(prev_tb, obj, audit)
                if _can_stitch_tables(prev_tb, obj):
                    _stitch_table_into(prev_tb, obj, audit)
                    stitched_merges += 1
                    continue
            stitched_items.append((kind, obj))

        # 合成标准 OOXML Document 并同步记录 pdf_layout_hints
        flow.join_overlays(stitched_items, audit)
        flow.tag(stitched_items, toc_pages)
        if "text" in features:
            flow.mark_lists(stitched_items)
            flow.repair_words(stitched_items, audit)
        blocks = []
        para_cnt = 0
        tbl_cnt = 0
        heading_cnt = 0
        images_embedded = 0
        body_idx = 0
        layout_hints: list[dict] = []

        def _emit_paragraph(lines_grp: list[LineRec], h_level: int | None):
            nonlocal para_cnt, heading_cnt, body_idx
            # 用 CJK 感知拼接得到完整标题文本
            full_txt = ""
            for lr_i in lines_grp:
                seg = _xml_safe(lr_i.text.strip())
                if seg:
                    if full_txt and getattr(lr_i, "_join_word", False):
                        full_txt = full_txt[:-1] + seg
                    else:
                        full_txt = _join_text_smart(full_txt, seg) if full_txt else seg
            full_txt = full_txt.strip()
            if not full_txt:
                return

            origin.append(
                dict(
                    block=body_idx,
                    kind="paragraph",
                    lines=[[line.page, line.x0, line.y0, line.x1, line.y1] for line in lines_grp],
                )
            )
            first_lr = lines_grp[0]
            fresh = first_lr.page in toc_pages and _norm_ws(full_txt) == "目录"
            if fresh:
                audit.append(dict(kind="annex_page", page=first_lr.page, before=first_lr.text))
            align = _infer_alignment(first_lr, margin_l, margin_r)
            is_centered = align == WD_ALIGN_PARAGRAPH.CENTER

            # 记录标题或显著视觉段落的 PDF 排版信号
            if (
                h_level is not None
                or first_lr.is_bold
                or first_lr.avg_size >= body_size + 1.0
                or is_centered
            ) and len(full_txt) <= 80:
                norm_t = _norm_ws(full_txt)
                if len(norm_t) >= 2:
                    layout_hints.append(
                        {
                            "body_idx": body_idx,
                            "norm": norm_t,
                            "text": full_txt,
                            "pdf_page": first_lr.page,
                            "font_size": round(first_lr.avg_size, 1),
                            "bold": bool(first_lr.is_bold or h_level is not None),
                            "centered": is_centered,
                            "zone_kind": "heading" if h_level is not None else "visual",
                        }
                    )

            refs = [dict(page=line.page, bbox=[line.x0, line.y0, line.x1, line.y1]) for line in lines_grp]
            blocks.append(
                dict(
                    id=body_idx,
                    kind="paragraph",
                    text=full_txt,
                    level=h_level,
                    centered=is_centered,
                    align=int(align) if align is not None else None,
                    fresh=fresh,
                    list_item=getattr(first_lr, "_item", False),
                    balanced_title=getattr(first_lr, "_title", False),
                    reflow=any(getattr(line, "_continuation", None) is not None for line in lines_grp[1:]),
                    lines=[
                        dict(asdict(line), join_word=bool(i and getattr(line, "_join_word", False)))
                        for i, line in enumerate(lines_grp)
                    ],
                    refs=refs,
                    zone=(
                        "toc"
                        if _TOC_LEADER_RE.search(full_txt)
                        else "note"
                        if re.match(r"^(注[：:]|说明[：:]|注意事项)", full_txt)
                        else "heading"
                        if h_level
                        else "body"
                    ),
                    **refs[0],
                )
            )
            heading_cnt += int(h_level is not None)
            para_cnt += 1
            body_idx += 1

        buf_lines: list[LineRec] = []
        buf_heading: int | None = None

        def _flush_buf():
            nonlocal buf_lines, buf_heading
            if buf_lines:
                _emit_paragraph(buf_lines, buf_heading)
                buf_lines = []
                buf_heading = None

        for kind, obj in stitched_items:
            if kind == "table":
                _flush_buf()
                if blocks and blocks[-1]["kind"] == "table":
                    # Keep a layout-only separator in the body index so Word
                    # readers and the block/hint indices do not drift apart.
                    blocks.append(
                        dict(
                            id=body_idx,
                            kind="paragraph",
                            layout="table_separator",
                            page=obj.page,
                            bbox=[obj.bbox[0], obj.bbox[1], obj.bbox[2], obj.bbox[1]],
                            text="",
                            lines=[],
                            refs=[],
                            level=None,
                            align=None,
                            centered=False,
                            fresh=False,
                            zone="layout",
                        )
                    )
                    origin.append(dict(block=body_idx, kind="paragraph", lines=[]))
                    para_cnt += 1
                    body_idx += 1
                origin.append(
                    dict(
                        block=body_idx,
                        kind="table",
                        page=obj.page,
                        end=obj.end_page,
                        bbox=obj.bbox,
                        cols=obj.ncols,
                        rows=obj.nrows,
                    )
                )
                blocks.append(
                    dict(
                        id=body_idx, kind="table", text="\n".join(c.text for c in obj.cells), **asdict(obj)
                    )
                )
                if getattr(obj, "_stream", False):
                    blocks[-1]["layout"] = "stream_table"
                    blocks[-1]["stream_header"] = obj._stream_header
                tbl_cnt += 1
                body_idx += 1
                continue
            if kind == "image":
                _flush_buf()
                blocks.append(dict(id=body_idx, kind="image", text="", **asdict(obj)))
                if not obj.xref:
                    blocks[-1]["source_spans"] = [
                        i
                        for i, span in enumerate(sources[obj.page - 1])
                        if figures.contains(obj.bbox, span["bbox"])
                    ]
                origin.append(dict(block=body_idx, kind="image", page=obj.page, bbox=obj.bbox))
                para_cnt += 1
                body_idx += 1
                continue

            if kind in ("caption", "margin_note"):
                _flush_buf()
                start = len(blocks)
                _emit_paragraph(obj, None)
                if len(blocks) > start:
                    blocks[-1]["layout"] = kind
                    if kind == "caption":
                        blocks[-2]["caption_id"] = blocks[-1]["id"]
                continue
            lr: LineRec = obj
            if getattr(lr, "_form_blank", False):
                _flush_buf()
                _emit_paragraph([lr], None)
                continue

            h_lvl = _detect_heading_level(
                lr.text,
                lr.avg_size,
                lr.is_bold,
                body_size,
                _infer_alignment(lr, margin_l, margin_r),
                toc_map.get(lr.page, []),
                lr.page in toc_pages,
            )
            if buf_lines and getattr(lr, "_title_tail", None) is buf_lines[-1]:
                audit.append(dict(kind="title_reflow", page=lr.page, before=[buf_lines[-1].text, lr.text]))
                buf_lines.append(lr)
                continue
            if h_lvl == 3 and getattr(lr, "_wraps", False) and len(lr.text.strip()) >= 23:
                h_lvl = None
            if (
                buf_lines
                and not buf_heading
                and not h_lvl
                and getattr(lr, "_continuation", None) is buf_lines[-1]
            ):
                if not _should_join_lines(buf_lines[-1], lr, margin_l, margin_r, body_size, False, False):
                    audit.append(
                        dict(kind="line_reflow", page=lr.page, before=[buf_lines[-1].text, lr.text])
                    )
                buf_lines.append(lr)
                continue
            if buf_lines and _should_join_lines(
                buf_lines[-1],
                lr,
                margin_l,
                margin_r,
                body_size,
                buf_heading is not None,
                h_lvl is not None,
            ):
                buf_lines.append(lr)
            else:
                _flush_buf()
                buf_lines = [lr]
                buf_heading = h_lvl

        _flush_buf()
        model = dict(
            version="restore-v1-experimental",
            pages=n_pages,
            body_size=body_size,
            blocks=blocks,
            pdf_sha256=_sha256_file(pdf_path),
            toc_pages=sorted(toc_pages),
            sizes=[[pg.rect.width, pg.rect.height] for pg in pdf],
            audit=audit,
            warnings=warnings,
            source=sources,
        )
        formfields.align_form_lines(model)
        formfields.decorate(model, geometries, _normalize_cjk_radicals)
        _decorate(model)
        if model_only:
            return model
        doc, images_embedded = render(model, pdf, profile)
        if verify:
            from .verification import check

            doc, model["verification"] = check(doc, model)
            quality = model["verification"]
            chosen = quality[quality["selected"]]
            if any(
                chosen[k]
                for k in (
                    "blank_pages",
                    "overflow",
                    "numeric_differences",
                    "detached_captions",
                    "clipped_images",
                    "order_breaks",
                    "missing_or_ambiguous",
                )
            ):
                warnings.append(dict(reason="render differences need review", page=None))

        if report_path:
            _write_json_atomic(str(Path(report_path).with_name("model.json")), model)
    finally:
        pdf.close()

    # 原子落盘 + OOXML 可读性校验
    out_abs = os.path.abspath(out_docx_path)
    out_dir = os.path.dirname(out_abs)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    fd, tmp_docx = tempfile.mkstemp(prefix=".pdf_direct_", suffix=".docx", dir=out_dir or None)
    os.close(fd)
    try:
        doc.save(tmp_docx)
        with open(tmp_docx, "rb") as fh:
            if fh.read(4) != _ZIP_MAGIC:
                raise PdfDirectIngestError("PDF 直解产出的 Word 文件头异常")
        # 轻量校验 python-docx 可正常重开
        Document(tmp_docx)
        os.replace(tmp_docx, out_abs)
    except Exception:
        if os.path.exists(tmp_docx):
            try:
                os.unlink(tmp_docx)
            except OSError:
                pass
        raise

    pdf_sha = _sha256_file(pdf_path)
    restored_sha = _sha256_file(out_abs)
    elapsed_ms = int((time.perf_counter() - t0) * 1000)

    if hints_path:
        _write_json_atomic(
            hints_path,
            {
                "version": "1.0",
                "source": "pdf_direct_ingest",
                "restored_sha256": restored_sha,
                "pdf_sha256": pdf_sha,
                "body_font_size": round(body_size, 1),
                "hints": layout_hints,
            },
        )

    report = {
        "version": "1.0",
        "engine": "anchordoc.restore",
        "revision": "restore-v2-experimental",
        "features": sorted(features),
        "profile": profile,
        "audit": audit,
        "warnings": warnings,
        "origin": origin,
        "status": "synthesized",
        "pdf_sha256": pdf_sha,
        "restored_sha256": restored_sha,
        "pages": n_pages,
        "paragraphs": para_cnt,
        "headings": heading_cnt,
        "tables": tbl_cnt,
        "raw_tables": raw_table_cnt,
        "stitched_table_merges": stitched_merges,
        "unclipped_header_cells": unclipped_header_cells,
        "demerged_table_rows": demerged_table_rows,
        "underlines_injected": underlines_injected,
        "header_footer_stripped": header_footer_stripped,
        "radicals_fixed": radicals_fixed,
        "images_in_pdf": images_in_pdf,
        "watermark_xrefs_filtered": len(watermark_xrefs),
        "images_embedded": images_embedded,
        "layout_hints_count": len(layout_hints),
        "body_size": round(body_size, 1),
        "margins": [round(margin_l, 1), round(margin_r, 1)],
        "digital_quality": qual,
        "elapsed_ms": elapsed_ms,
    }
    if verify:
        report["verification"] = model["verification"]
    if report_path:
        _write_json_atomic(report_path, report)
    return report


def table_obj(data):
    base = {f.name: data[f.name] for f in fields(TableBlock) if f.name in data}
    base["cells"] = [
        GridCellSpec(
            **{f.name: c[f.name] for f in fields(GridCellSpec) if f.name in c and f.name != "nested"},
            nested=table_obj(c["nested"]) if c.get("nested") else None,
        )
        for c in data["cells"]
    ]
    return TableBlock(**base)


def render(model, pdf, profile="song"):
    doc = Document()
    images = 0
    numeric = []
    for b in model["blocks"]:
        if b.get("layout") == "table_separator":
            gap = doc.add_paragraph()
            gap.paragraph_format.space_before = gap.paragraph_format.space_after = Pt(0)
            gap.paragraph_format.line_spacing = Pt(1)
        elif b["kind"] == "table":
            table = table_obj(b)
            table._stream = b.get("layout") == "stream_table"
            table._stream_header = b.get("stream_header", False)
            element = _emit_table_ooxml(doc, table)
            if table._stream:
                numeric.append((element, table))
        elif b["kind"] == "image":
            img = ImageBlock(**{f.name: b[f.name] for f in fields(ImageBlock)})
            caption = model["blocks"][b["caption_id"]]["text"] if "caption_id" in b else ""
            labels = " ".join(model["source"][img.page - 1][i]["text"] for i in b.get("source_spans", ()))
            if _emit_image_block(doc, pdf, img, caption, labels):
                images += 1
            else:
                model["warnings"].append(dict(page=b["page"], reason="image", block=b["id"]))
        else:
            if (
                b["page"] in model.get("toc_pages", ())
                and b.get("zone") == "toc"
                and re.fullmatch(r"(.+?)[.．·…]{4,}\s*(\d{1,4}|错误[！!]未定义书签。)", b["text"])
            ):
                p = doc.add_paragraph()
                typography.toc_entry(p, b, doc)
            elif b["level"] is not None:
                p = doc.add_heading("", level=b["level"])
                flags = [
                    s["underline"]
                    for line in b["lines"]
                    for s in line["spans"]
                    for ch in s["text"]
                    if ch.strip()
                ]
                pos = 0
                run = None
                prev = False
                for ch in b["text"]:
                    ul = (flags[pos] if pos < len(flags) else False) if ch.strip() else prev
                    if run is None or ul != prev:
                        run = p.add_run()
                        if ul:
                            run.underline = True
                    run.text += ch
                    prev = ul
                    pos += int(bool(ch.strip()))
                if b["centered"]:
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                p = doc.add_paragraph()
                if b["align"] is not None:
                    p.alignment = WD_ALIGN_PARAGRAPH(b["align"])
                for i, line in enumerate(b["lines"]):
                    if i and not line.get("join_word"):
                        prev = b["lines"][i - 1]["spans"][-1]["text"].rstrip()[-1:]
                        curr = line["spans"][0]["text"].lstrip()[:1]
                        if prev and curr and _join_text_smart(prev, curr) == prev + " " + curr:
                            p.add_run(" ")
                    spans = line["spans"]
                    if i + 1 < len(b["lines"]) and b["lines"][i + 1].get("join_word"):
                        spans = [*spans[:-1], dict(spans[-1], text=spans[-1]["text"][:-1])]
                    for sp in spans:
                        if not sp["text"]:
                            continue
                        r = p.add_run(_xml_safe(sp["text"]))
                        for attr in ("bold", "italic", "underline"):
                            if sp[attr]:
                                setattr(r, attr, True)
                        if abs(sp["size"] - model["body_size"]) >= 1.5:
                            r.font.size = Pt(round(sp["size"], 1))
            if b.get("layout") in ("caption", "margin_note"):
                typography.annotation(p, b)
            else:
                flow.format_body(p, b)
                if b.get("list_item") and not b["level"]:
                    p.paragraph_format.left_indent = Pt(14)
                    p.paragraph_format.first_line_indent = Pt(-14)
            if b["fresh"]:
                p.paragraph_format.page_break_before = True
    formfields.group_blanks(doc, model)

    typography.apply(doc, profile)
    for element, table in numeric:
        typography.numeric_grid(element, table)
    formfields.write_accents(doc, model)
    formfields.symbol_fonts(doc)
    return doc, images


def _inject_underlines_into_line(line, segments, used_seg_idxs):
    """Compatibility entry point for one-line clients."""
    choices = [
        (i, s)
        for i, s in enumerate(segments)
        if i not in used_seg_idxs and line.y0 + 2 <= s[2] <= line.y1 + 4.8
    ]
    count = _project_rules([line], [s for i, s in choices], [], line.page)
    used_seg_idxs.update(i for i, _ in choices)
    return count


def _index_source(page, raw, pno, audit):
    # Compact coordinate index, including table cell text. Keep the original code points.
    result = []
    seen = {}
    for block in raw["blocks"]:
        for line in block.get("lines", []):
            for sp in line["spans"]:
                text = sp["text"]
                if not text.strip():
                    continue
                rect = sp["bbox"]
                if sp.get("alpha", 255) == 0 or (sp.get("char_flags", 16) & 24) == 0:
                    raise PdfDirectIngestError(f"第 {pno} 页有不可见文字，须在原文件核实后再解析")
                if any(
                    ch == "\ufffd" or (0xE000 <= ord(ch) <= 0xF8FF and ch not in _PUA_SYMBOL_MAP)
                    for ch in text
                ):
                    audit.append(dict(kind="font_review", page=pno, bbox=rect, before=text))
                for c in sp["chars"]:
                    if not c["c"].strip():
                        continue
                    key = tuple(round(z, 1) for z in c["origin"])
                    if key in seen:
                        audit.append(
                            dict(kind="overlap", page=pno, bbox=c["bbox"], before=seen[key], after=c["c"])
                        )
                    seen[key] = c["c"]
                result.append(
                    dict(
                        font=sp.get("font"),
                        base=sp["origin"][1],
                        color=sp.get("color", 0),
                        size=round(sp["size"], 2),
                        bbox=rect,
                        text=text,
                        glyphs=[[round(z, 2) for z in c["bbox"]] for c in sp["chars"]],
                    )
                )
    # Flag paint-order occlusion separately from table clips. Do not reconstruct
    # concealed text under redaction-like opaque rectangles.
    covers = [
        d
        for d in page.get_drawings()
        if d.get("type") in ("f", "fs")
        and d.get("fill_opacity", 0) > 0.98
        and d["rect"].width > 7
        and d["rect"].height > 5
        and d.get("seqno", 0) > 0
        and any(t[0] == "re" for t in d.get("items", ()))
    ]
    if covers:
        for t in page.get_texttrace():
            if t["type"] != 0 or t.get("opacity", 1) == 0:
                continue
            for d in covers:
                if t["seqno"] >= d["seqno"]:
                    continue
                if all(d["rect"].contains(c[3]) for c in t["chars"]) and any(c[0] > 32 for c in t["chars"]):
                    audit.append(dict(kind="possible_mask", page=pno, bbox=t["bbox"]))
                    break
    return result


def _decorate(model):
    stack = []
    for block in model["blocks"]:
        block["text"]
        if block.get("level") and block.get("zone") != "toc":
            level = block["level"]
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, block["id"]))
        block["path"] = [v for _, v in stack]
        block["forms"] = []
        for cell in block.get("cells", [block]):
            for m in re.finditer(r"[□☐☑☒√✓✔]|[_＿]+", cell["text"]):
                mark = m[0]
                block["forms"].append(
                    dict(
                        row=cell.get("r0"),
                        col=cell.get("c0"),
                        offset=m.start(),
                        mark=mark,
                        kind="blank"
                        if mark[0] in "_＿"
                        else ("empty" if mark in "□☐" else ("review" if mark == "☒" else "checked")),
                    )
                )
    return model


def parse_model(pdf_path, *, check_digital_gate=True, features=None):
    return convert_pdf_to_docx(
        str(pdf_path), None, check_digital_gate=check_digital_gate, model_only=True, features=features
    )
