"""Synthetic tests for the optional restoration layer. No private samples required."""

import json
from hashlib import sha256

import pytest

from anchordoc import DocumentIndex
from anchordoc.restore import parse_pdf, restore_pdf, to_document

fitz = pytest.importorskip("pymupdf")
docx = pytest.importorskip("docx")
from anchordoc.restore.engine import PdfDirectIngestError  # noqa: E402


def draw_table(page, top, rows):
    x = (57, 232, 357, 538)
    for i in range(len(rows) + 1):
        y = top + i * 41
        page.draw_line((x[0], y), (x[-1], y))
    for col in x:
        page.draw_line((col, top), (col, top + len(rows) * 41))
    for i, row in enumerate(rows):
        for left, s in zip(x, row):
            page.insert_text((left + 12, top + i * 41 + 26), s, fontname="china-s", fontsize=11)


def sample(tmp_path, *, top=620, same=True):
    source = tmp_path / "two.pdf"
    header = ("编号", "名称", "说明")
    first = [
        header,
        ("1", "标准样本第一组", "应当完整保留此组数据"),
        ("2", "便携式实验装置", "实验过程由专人记录"),
        ("3", "双目光学", "需配套测试"),
    ]
    second = (
        [
            header,
            ("", "显微镜", "装置"),
            ("4", "控制终端样品", "检查环境与温度读数"),
            ("5", "智能检测模组", "逐项记录相关情况及结果"),
        ]
        if same
        else [
            ("评审项目", "最高分值", "评分依据"),
            ("响应完整程度", "五十分", "核验技术文件原件"),
            ("质量保障服务方案", "三十分", "逐项审查响应方案"),
            ("人员配备情况说明", "二十分", "核对在职人员名单"),
        ]
    )
    with fitz.open() as d:
        for y, rows in [(top, first), (78, second)]:
            page = d.new_page(width=595, height=842)
            draw_table(page, y, rows)
        d.save(source)
    return source


@pytest.mark.parametrize("top,same", [(120, False), (620, False), (120, True)])
def test_separate_tables(tmp_path, top, same):
    source = sample(tmp_path, top=top, same=same)
    out = tmp_path / "out"
    report = restore_pdf(source, out)
    assert report["tables"] == 2
    word = docx.Document(out / "restored.docx")
    assert len(word.tables) == 2
    assert word.tables[1].cell(0, 0).text == ("编号" if same else "评审项目")


def test_cross_page_anchor_and_search(tmp_path):
    source = sample(tmp_path)
    out = tmp_path / "out"
    report = restore_pdf(source, out)
    assert report["tables"] == 1 and report["stitched_table_merges"] == 1
    model = json.loads((out / "model.json").read_text())
    table = next(b for b in model["blocks"] if b["kind"] == "table")
    cell = next(c for c in table["cells"] if c["text"] == "双目光学显微镜")
    assert [(r["page"], r["text"]) for r in cell["refs"]] == [(1, "双目光学"), (2, "显微镜")]
    with fitz.open(source) as pdf:
        for r in cell["refs"]:
            assert r["text"] in pdf[r["page"] - 1].get_textbox(r["bbox"])
    assert docx.Document(out / "restored.docx").tables[0].cell(3, 1).text == "双目光学显微镜"
    doc = to_document(model)
    assert doc.sha256 == sha256(source.read_bytes()).hexdigest()
    assert "显微镜" in doc.page_text(2) and "显微镜" not in doc.page_text(1)
    assert len(DocumentIndex(doc).cards) == 2
    with pytest.raises(FileExistsError):
        restore_pdf(source, out)


@pytest.mark.parametrize("spacing", [12, 19])
def test_columns_are_not_interleaved(tmp_path, spacing):
    source = tmp_path / "columns.pdf"
    with fitz.open() as d:
        page = d.new_page(width=600, height=800)
        for i in range(12):
            for x, marker in [(45, "Left"), (325, "Right")]:
                page.insert_text(
                    (x, 105 + spacing * i),
                    f"{marker}{i:02d} Example sentence for testing reading order.",
                    fontsize=9,
                )
        d.save(source)
    model = parse_pdf(source)
    text = " ".join(b["text"] for b in model["blocks"])
    assert any("Left00" in b["text"] and "Left01" in b["text"] for b in model["blocks"]) == (spacing == 12)
    assert text.index("Left11") < text.index("Right00")
    assert any(row["kind"] == "column_order" for row in model["audit"])


def test_unruled_numeric_columns_warn(tmp_path):
    source = tmp_path / "grid.pdf"
    with fitz.open() as d:
        page = d.new_page()
        for i in range(6):
            page.insert_text((50, 110 + i * 22), f"Example data row {i}")
            for x in (335, 450):
                page.insert_text((x, 110 + i * 22), str(x + i))
        d.save(source)
    model = parse_pdf(source)
    assert {"page": 1, "reason": "possible unparsed numeric grid"} in model["warnings"]


@pytest.mark.parametrize("hidden", [True, False])
def test_no_hidden_or_empty_input(tmp_path, hidden):
    source = tmp_path / "bad.pdf"
    with fitz.open() as d:
        page = d.new_page()
        if hidden:
            page.insert_text(
                (60, 90), "Here is some visible source content on this page. Read these words.", fontsize=10
            )
            page.insert_text((60, 120), "Something invisible", render_mode=3)
        d.save(source)
    with pytest.raises(PdfDirectIngestError):
        restore_pdf(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()
