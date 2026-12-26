<div align="center">

<img src="https://raw.githubusercontent.com/ryanvii/AnchorDoc/main/assets/logo_400.png" width="72" height="72" alt="">

# AnchorDoc

**帮 AI Agent 在长 PDF 中找到证据，回到原页核对引文、数字和计算。**

[![PyPI](https://img.shields.io/pypi/v/anchordoc.svg)](https://pypi.org/project/anchordoc/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](pyproject.toml)
[![CI](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[English](README.md) · [快速上手](#快速上手) · [MCP](#mcp) · [Python](#python) · [Restore](#restore) · [基准测试](#基准测试)

**[在线核验苹果财报](https://ryanvii.github.io/AnchorDoc/?lang=zh) · [看 20 秒演示](https://ryanvii.github.io/AnchorDoc/demo-zh.mp4)**

减法算对了，答案为什么还差 84.66 亿美元？

</div>

AnchorDoc 让 Agent 按需阅读 PDF。先看目录，再找表格和附注，最后对照原文核实引文、复算结果。每个匹配的数字都可以追溯到 PDF 的页码和文本行。

对于带文字层的 PDF，目录解析、关键词检索和核验都能在本地运行，无需大模型或向量数据库。你可以单独使用这些功能，也可以在已有的 RAG 系统生成答案后加一道核验。

## AnchorDoc 与分块 RAG 对比

在 FinanceBench 的 84 份财报、150 道题上，AnchorDoc 的端到端回答准确率比 BGE 向量检索基线高 **46 个百分点**。

| 方法 | 证据页找全率@5 | 回答准确率 | 每题平均输入 Token |
| --- | ---: | ---: | ---: |
| 关键词 RAG（BM25） | 32.0% | 33.3% | 1,313 |
| 向量 RAG（BGE） | 48.7% | 39.3% | 约 1,400 |
| **AnchorDoc v0.6** | **89.3%** | **85.3%** | 10,780 |

如果前 5 个检索结果包含一道题的全部标注证据页，就算找全。三种方案都使用 `deepseek-v4-flash`，AnchorDoc 每题使用的输入 Token 更多。[评测方法与历史结果](benchmarks/LEADERBOARD.md#11-retrieval--end-to-end-comparison-all-150--150-official-questions)

## 快速上手

**剔除重组费用后，毛利率上升了吗？** 单看利润表，毛利率确实上升了。读完第 6 页的附注 7，结论就变了。

| 取数依据 | FY2023 | FY2024 | 变化 |
| --- | ---: | ---: | ---: |
| 第 2 页利润表披露的毛利率 | 36% | 40% | **上升 4 个百分点** |
| 结合第 6 页附注 7 调整后的毛利率 | 46% | 41% | **下降 5 个百分点** |

准备好 Python 3.10+ 和 Git，在 macOS 或 Linux 终端运行以下命令。[示例](examples/quickstart_verify.py)会生成两份模拟财报，无需 API Key。

```sh
git clone --depth 1 https://github.com/ryanvii/AnchorDoc.git
cd AnchorDoc
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python examples/quickstart_verify.py
```

有附注 7 时，示例沿引用补读第 6 页，用两页中的六个单元格复算，确认调整后的毛利率下降。去掉附注后，结果变为 `PARTIALLY_VERIFIED`。报表原值仍能核实，调整后的结论缺少依据。

如果只想查看自己的 PDF，运行 `python -m pip install anchordoc` 安装，再用 `anchordoc outline report.pdf` 查看目录。

[查看计算过程](docs/evidence-sufficiency.md) · [复现苹果财报核验](docs/playground.md) · [命令行指南](docs/usage.md)

## MCP

安装 [uv](https://docs.astral.sh/uv/)，把 `/path/to/pdfs` 换成你允许客户端读取的目录，按客户端选择一条命令。

```sh
# Claude Code
claude mcp add anchordoc -- uvx anchordoc mcp --root /path/to/pdfs

# Codex CLI
codex mcp add anchordoc -- uvx anchordoc mcp --root /path/to/pdfs
```

> 请找出年报里的 FY2025 营收，列出原文行、年份表头和页码，核对数字是否来自 FY2025 这一列。

服务端提供四个只读工具。`doc_outline` 查看目录，`doc_locate` 定位候选页，`doc_read` 读取选定内容，`doc_verify` 核对引文和计算。服务端自身不调用模型，客户端可能把摘录发送给模型服务商。

[JSON 配置](docs/usage.md#mcp-clients) · [MCP 注册表](https://registry.modelcontextprotocol.io/v0.1/servers?search=anchordoc)

## Python

**页码正确，数字也在原文中，为什么核验失败？** [另一份示例财报](benchmarks/numeric-spot-check/filing.pdf#page=2)第 2 页列出了两年的营收，单位为百万美元。FY2025 是 **1,420**，FY2024 是 **1,421**。在仓库根目录运行下面的代码，试着把上一年的数字交给核验器。

```python
from anchordoc import DocContext

doc = DocContext.open("benchmarks/numeric-spot-check/filing.pdf")
page = doc.locate("Total revenue", k=1)["hits"][0]["p"]
result = doc.verify(operands=[{
    "name": "revenue", "row_label": "Total revenue", "page": page,
    "period": "FY2025", "value": 1421, "unit": "million",
}])
print(result["verdict"], result["error_codes"], result["operands"][0]["line_anchor"])
```

```text
FAILED ['PERIOD_MISMATCH'] p2:L05
```

把 `1421` 改成 `1420`，这项取数就能通过。`p2:L05` 表示 PDF 第 2 页提取文本的第 5 行。报告中的 `verified_scope` 列出核验通过的范围。找到一个数字或一句引文，仍不足以证明整段结论成立。

[复算公式与解读结果](docs/usage.md#checking-a-calculation)

## 更多用法

| 任务 | 指南 |
| --- | --- |
| 针对 PDF 提问，导出带原页图片的 HTML 报告 | [配置模型与问答](docs/usage.md#model-backed-queries) |
| 材料中写了“完全响应”，继续查找签收凭证 | [清单审查与补查范围](docs/evidence-audit.md) |
| 跨财报核对金额，或根据补充文件更新审查依据 | [多文档核验](docs/multi-document.md) |

## Restore

可选的实验模块 Restore 可以生成可编辑的 Word 文档、记录原文坐标的 JSON 和转换诊断报告。请指定一个尚未创建的输出目录。

```sh
python -m pip install 'anchordoc[restore]'
python -m anchordoc.restore input.pdf results/my-document
```

纯扫描件需要先做 OCR，复杂宽表可能会转成普通段落。[从 Word 追溯到 PDF 原页](docs/usage.md#restore-and-trace) · [还原原理与实测](docs/restore-experiment.md) · [第三方代码说明](THIRD_PARTY/README.md)

## 基准测试

下表记录了不同任务在历史版本上的实测结果，均使用了模型。要单独测试本地核验器，可以运行[合成回归测试](benchmarks/run_adversarial_verify.py)。

| 数据集 | 样本 | 指标 | 结果 |
| --- | --- | --- | ---: |
| FinanceBench | 84 份财报，150 题 | 端到端准确率 | 85.3% |
| MMLongBench-Doc | 7 份 PDF，101 题 | 总体准确率 | 68.3% |
| ContractNLI-Long | 150 个测试样本 | 宏平均 F1 | 81.3% |

[版本、对照组与复现方法](benchmarks/LEADERBOARD.md) · [跨文件检索](benchmarks/COLLECTION.md) · [错误案例分析](benchmarks/READERS.md)

## 我们为 Awesome LLM Apps 贡献的教程

我们为 [Awesome LLM Apps](https://github.com/Shubhamsaboo/awesome-llm-apps) 编写了独立教程 [Financial Claim Verifier](https://github.com/Shubhamsaboo/awesome-llm-apps/tree/main/rag_tutorials/financial_claim_verifier)。教程演示了即使计算过程完全正确，取错年份也会把 **25%** 的毛利率算成 **30%**。示例可以脱离 AnchorDoc 运行。[PR #1570 合并记录](https://github.com/Shubhamsaboo/awesome-llm-apps/pull/1570)

---

[Apache 2.0 许可](LICENSE) · [参与贡献](CONTRIBUTING.md) · [安全政策](SECURITY.md) · [引用方式](CITATION.cff) · [DOI](https://doi.org/10.5281/zenodo.24453580)
