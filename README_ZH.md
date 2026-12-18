<div align="center">

# ⚓ AnchorDoc

**让 AI Agent 在长 PDF 中找到证据，回到原页核对答案。**

[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![CI](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml/badge.svg)](https://github.com/ryanvii/AnchorDoc/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/anchordoc.svg)](https://pypi.org/project/anchordoc/)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24453580.svg)](https://doi.org/10.5281/zenodo.24453580)
[![合成回归](https://img.shields.io/badge/合成回归%2033题-22%2F22%20拦截%20%7C%200%2F11%20误拦-059669.svg)](#独立复算与对抗核验拿任意外部-ai-结论来验v093零-api-key)
[![FinanceBench](https://img.shields.io/badge/FinanceBench%20150%2F150-85.3%25%20E2E%20%7C%2096%25%20数值表-16a34a.svg)](benchmarks/LEADERBOARD.md)
[![MMLongBench](https://img.shields.io/badge/MMLongBench--Doc-68.3%25%20E2E%20%7C%2054.5%25%20图表-2563eb.svg)](benchmarks/LEADERBOARD.md)
[![ContractNLI](https://img.shields.io/badge/ContractNLI--Long-81.3%25%20F1%20%7C%2010%25%20FER-7c3aed.svg)](benchmarks/LEADERBOARD.md)
[![MCP Registry](https://img.shields.io/badge/MCP%20官方注册表-io.github.ryanvii%2Fanchordoc-0f172a.svg)](https://registry.modelcontextprotocol.io/v0.1/servers?search=anchordoc)
[![AnchorDoc MCP server](https://glama.ai/mcp/servers/ryanvii/AnchorDoc/badges/score.svg)](https://glama.ai/mcp/servers/ryanvii/AnchorDoc)

[English](README.md) | **简体中文**

</div>

---

**AnchorDoc** 在本地解析带文字层的 PDF，保留原文页码和位置。Agent 可以从目录找到相关章节，沿附注跨页检索，再回到具体行核对引文、年份和金额。需要编辑时，可用 [Restore 实验模块](#restore) 导出 Word，并在配套 JSON 中查看原文坐标。

```mermaid
flowchart TD
    A["AnchorDoc<br/>零 LLM 文档结构解析"] --> B["原文锚点<br/>PDF 页码与文字位置"]
    B --> N["Navigate · 导航<br/>目录与页码"]
    B --> R["Retrieve · 检索<br/>跨页证据"]
    B --> V["Verify · 核验<br/>引文与计算"]
    B -.-> D["Restore · 还原<br/>可选实验模块"]
    D --> O["Word + JSON"]
    classDef optional stroke-dasharray:5 3
    class D,O optional
```

结构解析、按词检索、确定性核验和文档还原无需调用大模型。生成式问答和视觉识别可单独接入模型。

### 页码引对了，年份却抄错了

AI 回答：“FY2025 营收为 **1,421 百万美元**”，并引用了第 2 页。打开[样本财报 PDF](benchmarks/numeric-spot-check/filing.pdf#page=2)，这一页确实有营收这一行，也确实有这个数字：

| 单位：百万美元 | FY2025 | FY2024 |
| --- | ---: | ---: |
| Total revenue（总营收） | 1,420 | 1,421 |

安装 AnchorDoc 0.12.0 后，在仓库根目录运行：

```bash
anchordoc verify-claim benchmarks/numeric-spot-check/filing.pdf \
  --operands-json '[{"name":"revenue","row_label":"Total revenue","period":"FY2025","value":1421,"unit":"million","page":2}]'
```

报告返回 `FAILED` 和 `PERIOD_MISMATCH`，定位到第 2 页第 5 行（`p2:L05`，退出码为 2）。答案抄的是 FY2024 那一列。把命令里的 `1421` 改成 `1420`，FY2025 的这项取数就会通过。这个例子使用合成财报，无需 API Key。

### 我们为 Awesome LLM Apps 贡献的教程

我们为 [Awesome LLM Apps](https://github.com/Shubhamsaboo/awesome-llm-apps) 编写了独立教程 [Financial Claim Verifier](https://github.com/Shubhamsaboo/awesome-llm-apps/tree/main/rag_tutorials/financial_claim_verifier)。[PR #1570 合并](https://github.com/Shubhamsaboo/awesome-llm-apps/pull/1570)时，该仓库已有超过 14.8 万颗星。

教程里的 AI 引对了页码，计算过程也没错，却取了 FY2024 那一列的数字，报出 FY2025 毛利率为 **30%**。逐一核对营收和成本所属的年份后，重算得到 **25%**。运行这个示例无需安装 AnchorDoc，也不需要 API Key。

### 沿着附注跨页核对毛利率

> **AnchorDoc 最核心的一幕：** 假设你问 *“剔除一次性重组费用后，FY2024 毛利率相对 FY2023 是否扩张？”* 第一轮读完综述（第 1 页）和利润表（第 2 页），报表毛利率从 `36.0%` 升至 `40.0%`（**`+4.0 pp`，表面看是“扩张”**）。但 AnchorDoc 的证据充分性检查发现：利润表与正文指向未读附注 **`See Note 7`**，还缺“多少重组费用计入了营业成本（COGS）”的归属口径，于是自动发起第二轮补查命中 **第 6 页（`Note 7`）**，跨第 2 页与第 6 页单元格重算调整后毛利率（`46.0% → 41.0%`），**多读一页直接把答案反转成“否（收缩 `-5.0 pp`）”**；如果把 `Note 7` 从 PDF 里抽掉，系统则诚实输出 `PARTIALLY_VERIFIED`（确认报表毛利率上升 `+4.0 pp`，调整后口径因缺附注 `INSUFFICIENT_EVIDENCE`，绝不编造）。

### 10 秒亲手跑通这一幕（干净克隆 · 0 外网下载 · 0 API Key）

```bash
git clone https://github.com/ryanvii/AnchorDoc.git && cd AnchorDoc
pip install -e .
python3 examples/quickstart_verify.py
```

一次命令在**可复现的 6 页合成财报案例**上背靠背运行两组真实计时（`time.perf_counter()`）、零硬编码页码、零硬编码操作数的完整闭环：
- **Run A（完整 6 页财报，含第 6 页 Note 7）**：第一轮命中 `[1, 2]`（核验报表 `+4.0 pp`）→ 识别缺失 `Note 7` → 第二轮补读 `[6]` → 跨页绑定 6 个原表单元格（`p2:L03`, `p2:L04`, `p6:L05`）→ 结论反转为 **`-5.0 pp`（`VERIFIED`）**；
- **Run B（抽掉 Note 7 的 5 页财报）**：第二轮全书补查未见 Note 7 → 拒绝硬猜 → 返回 **`PARTIALLY_VERIFIED`（`INSUFFICIENT_EVIDENCE`）**。

![AnchorDoc 演示预览](assets/demo_preview.gif)

> **完整 1080p 高清演示视频**：[中文 1080p 演示视频 (MP4)](https://github.com/ryanvii/AnchorDoc/releases/download/v0.9.1/anchordoc_launch_zh.mp4) · [English 1080p Demo (MP4)](https://github.com/ryanvii/AnchorDoc/releases/download/v0.9.1/anchordoc_launch_en.mp4)

### Restore

**v0.12.0 新增的可选实验模块。** 安装 Restore 后，可将带文字层的 PDF 还原为可编辑的 Word 和带原文坐标的 JSON。请选择尚未创建的输出目录。

```bash
python3 -m pip install 'anchordoc[restore]>=0.12.0'
python3 -m anchordoc.restore input.pdf results/my-document
```

要复现仓库里的财报示例，在仓库根目录运行以下命令。

```bash
python3 -m pip install -e '.[restore]'
python3 examples/restore_and_trace.py results/filing
```

[示例](examples/restore_and_trace.py) 把年份错位示例中的[三页财报](benchmarks/numeric-spot-check/filing.pdf)还原为 `restored.docx`，用 `model.json` 保留原文位置，并将还原警告写入 `report.json`。它从 JSON 读取原始页的文字，通过 `DocContext` 找回 `p2:L05`。核验 FY2025 营收时，`1,421` 触发 `PERIOD_MISMATCH`，`1,420` 通过该项取数核验。Word 重新分页后，锚点仍指向 PDF 第 2 页。

扫描件需先做 OCR，复杂宽表可能退回普通段落。Restore 通过 Python 或命令行使用，不改变现有 MCP 工具。可选依赖包括 PyMuPDF、python-docx 和 lxml。[第三方代码说明](THIRD_PARTY/README.md) · [还原原理、边界与实测](docs/restore-experiment.md) · [检索与核验架构](assets/architecture.svg)

---

## 核心对比（统一底座 `deepseek-v4-flash`, `temperature=0`, Apache-2.0 `pypdfium2`）

AnchorDoc 和 PageIndex 都支持 **无向量检索（vectorless RAG）**。下表的 LLM 预建树是本项目自建的 12 页窗口基线。在相同的 39 道题上，这个基线的端到端准确率为 35.9%，AnchorDoc v0.5 为 79.5%。我们另用同一份模拟财报核对了三条结论：官方 PageIndex SDK 和修复后的 AnchorDoc 都识别出了抄错年份的数字。[样本与原始结果](benchmarks/LEADERBOARD.md#numeric-claim-check-with-the-official-pageindex-sdk)。[实验明细](benchmarks/LEADERBOARD.md#12-upfront-indexing-cost-vs-pageindex-style-llm-tree-indexing-8-sec-10-ks-1814-pages-39-questions) · [PageIndex](https://github.com/VectifyAI/PageIndex)

| 方案 | 建索引成本（250 页 PDF） | FinanceBench 全量 150 题 E2E | 多页证据找全 (AllGold@5) | MMLongBench-Doc (101 题) |
|---|---:|---:|---:|---|
| 传统平铺切块 BM25 | `0.3s` · `0` 次 LLM | `33.3%` | `32.0%` | `36.6%`（图表 `0.0%`） |
| Dense 向量 RAG（`BGE-small` ONNX） | `47.6s`（向量推理） | `39.3%` | `48.7%` | 纯图 PPT 不可读 |
| LLM 预建树（PageIndex 风格 12 页窗口） | `11.4s` · `19.2` 次 · `33k` tok | `35.9%` *（39 题子集）* | `43.6%` *（39 题子集）* | 需逐页调 VLM |
| **⚓ AnchorDoc（`v0.9.3`）** | **`0.33s` · `0` 次 LLM** *（热重载 `3.9ms`）* | **`85.3%`** *（数值表 `96.0%` · `auto` 路由 `84.7%`）* | **`89.3%`** *（数值表 `100%`）* | **`68.3%`** *（图表 `54.5%`）* |

*注：上表统一使用同底座模型（`deepseek-v4-flash`, `temperature=0`）。`v0.9.x` 完整保留核心检索与裁决引擎向后兼容，并在 `v0.9.0–v0.9.3` 中新增独立答案复算核验层与跨页引用充分性检测；完整消融与跨模型（官方 `DeepSeek-V4.1-Flash`）明细见 [benchmarks/LEADERBOARD.md](benchmarks/LEADERBOARD.md)。*

---

## 独立复算与对抗核验：拿任意外部 AI 结论来验（`v0.9.3`，零 API Key）

无论你的团队用 **传统 RAG、PageIndex 还是超长上下文大模型** 生成了财报或合同结论，交付签字前都可以直接把「PDF + 外部结论」丢给 AnchorDoc 做确定性把关。每份报告均分域汇报已证实范围（`checks: {quotes, operands, computation, claim_alignment}` + `verified_scope`），并给出四态诚实判定（`VERIFIED` | `PARTIALLY_VERIFIED` | `FAILED` | `UNVERIFIED`）：

- **`QUOTE_SIGN_FLIP` / `SIGN_FLIP`**：正负号翻转（`-12%` 冒充 `12%`，哪怕同页别处正好有 `+12%` 也拦截）、会计括号负数 `$(145)` / `(8.4%)` 误读为正；
- **`PERIOD_MISMATCH` / `CLAIM_PERIOD_MISMATCH`**：同时拦截单元格取数串年（拿 FY2023 的 `378` 冒充 FY2024）以及结论文字串年（算式与操作数均为 `FY2024` 且算出 `480`，但结论句写成 `FY2023`）；
- **`CLAIM_METRIC_MISMATCH`**：保留 `computation="verified"`（计算已核验），同时拦截指标偷换——例如用 `rev - cogs = 480`（毛利）冒充同表中的 `Net Income / 净利润`（同页实际净利润为 `125`）；
- **`UNIT_SCALE_MISMATCH`**：百万（`in millions`）与十亿（`billions`）偷换（同时放行合法换算如 `$1,200M == $1.2B`）；
- **`PP_VS_PCT_CONFUSION`**：基于 AST 根结构精确区分单比率增速（`(a-b)/b*100` → `%`）与双比率差值（`(gp24/rev24*100) - (gp23/rev23*100)` → `pp`）；
- **`FORMULA_OPERAND_UNBOUND`** 标记缺少来源的变量和取数。例如只有 `cogs` 的单元格证据时，`(550 - cogs) / 550 * 100` 中的 550 仍待核验。比值转为百分数时，核验器识别换算因子 100。显式写入的 `20%` 需要百分数证据。原文取数按印出的数值匹配，复算结果可以按结论给出的小数位数舍入。
- **`CLAIM_UNSUPPORTED_BY_EVIDENCE` / `CLAIM_ENTAILMENT_NOT_CHECKED`（分域诚实）**：纯引文模式下，引文存在仅证实“引文已找到”（`quotes=verified`），**绝不**把整条自由文本结论判为 `VERIFIED` —— 彻底封堵无关引文与“同数字跨指标偷换”（例如拿“资产负债率不得超过 65.0%”的引文冒充“FY2024 毛利率为 65.0%”）。

### 干净克隆 1 秒复现合成对抗回归集（0 外网下载 · 0 API Key）

```bash
python3 benchmarks/run_adversarial_verify.py
```

| 核验器（33 题合成回归集：22 个对抗陷阱 + 11 条合法正确答案） | 错答案非绿勾率 (↑) | 陷阱判定拆分 | 错答案漏放 (↓) | 正确答案误拦 (↓) | 精确错因归类 |
|---|---:|---|---:|---:|---:|
| 朴素字母数字引文与宽松数值检查 | `27.3%` (6/22) | `6 FAILED` | `72.7%` (16/22) | `9.1%` (1/11) | — |
| **⚓ AnchorDoc `v0.9.3`（`verify_claim` / `doc_verify`）** | **`22 / 22`** | **`20 FAILED` + `2 PARTIALLY_VERIFIED`** | **`0 / 22`** | **`0 / 11`** | **`22 / 22`** |

*注：本 33 题为干净环境可 1 秒运行的确定性合成回归集，用于持续验证已知高危漏洞类（符号、年份、量纲、百分点、公式洗白、指标偷换）的防回退，不代表任意真实未见财报上的统计漏放率估计。*

![AnchorDoc 公开基准对比](assets/benchmark_comparison.svg)

---

## 三大国际公开基准实测（401 道官方题，全量可复现）

1. **FinanceBench 官方全量 150 / 150（84 份真实 SEC 年报/季报，12,013 页）**
   - 建索引耗时 **27.6 秒（`0.33s/份`），0 次 LLM 调用**（比 CPU Dense BGE 快 **145 倍**，比 LLM 预建树快 **91 倍**）；
   - **`v0.6` 单次查询感知定位器**：页级召回跃升至 **Hit@5 `93.3%`（+8.6pp）/ AllGold@5 `89.3%`（+8.0pp）**（Dense BGE 仅 `58.0% / 48.7%`），同时单题 Prompt Token 下降 **23.8%**（`14,150 → 10,780`）、调用次数下降 **22.4%**（`5.35 → 4.15`）；
   - 端到端准确率 **`85.3%`**（**+6.6pp**，配对 McNemar $p=0.0129$，为 Dense BGE `39.3%` 的 **2.17 倍**）；全部 50 道硬数值报表题 **`100.0%` 找全 / `96.0%`（48/50）端到端准确**；在官方 **`DeepSeek-V4.1-Flash`** API 独立复现 **Hit@5 `92.0%` / E2E `82.7%`**（数值报表 `92.0%`，操作数原文溯源 **`101/101`**）。
2. **MMLongBench-Doc（NeurIPS 2024，7 份多模态 PDF 101 题 + 10 份未见盲测 PDF 492 页 91 题）**
   - **`v0.7` `full_pool` + 三值门禁 + 2×2 高分放大**：7 份测试集端到端总准进一步升至 **`68.3%`**，图表问答跃升至 **`54.5%`**（较 v0.5 `24.2%` **提升 2.25 倍**），不可答拒答稳守 **`83.3%`**；
   - **严格未见盲测（`v0.6.0`，10 份全新 PDF 共 492 页，含 52 道图表题）**：检索 Hit@5 **`91.0%`**，图表问答实打实 **`50.0%`**（ChunkRAG 仅 `1.9%`），总准 **`50.5%`**（领先 ChunkRAG +19.7pp）。
3. **ContractNLI-Long（长法律合同 150 题 `test` + 34 份未见合同 150 题 `dev` 盲测）**
   - **`v0.7` 两阶段逻辑 NLI + 自适应 `ReadAll` 路由**：`test-150` 达 **`81.3%` F1 / `10.0%` FER**；在完全未见的 `dev-150` 盲测集上，`route=auto` 在准确率统计持平（`79.3%` vs `78.0%`，Macro-F1 `79.5%` vs `77.9%`）的前提下将 LLM 调用次数直降 **41%**（`~3.0 → 1.77 次/题`）。
4. **文档级 SQLite WAL 持久化（`BundleStore`）与前缀稳定 KV 缓存（`v0.8.0`）**
   - 84 份年报（12,013 页）冷解析 `22.13s` → **热重载仅 `0.330s`（快 `67.1×`，单份 `3.9 ms`）**，且持久化昂贵的 `VisionPageCard` 实现零渲染、零重复 VLM 费用热启动。
   - **T7 3 轮实时方差与真实前缀缓存审计**（30 道多问题共享年报 SEC 10-K 题，官方 `DeepSeek-V4.1-Flash`, `temp=0`）：实时 3 轮 E2E **`85.55% ± 3.85%`**，逐字引文校验 **`100.0% ± 0.0%`**（90/90），前缀稳定 `nav` 触发真实服务端 KV 缓存命中率 **`54.7% ± 10.7%`**（热态最高 **`65.1%`**），离线 SHA 重放方差严格 **`0.00%`**。

---

## AI Agent 渐进式 MCP 服务端（零 API Key）

让 **Claude Code、Cursor、Windsurf、Antigravity、Devin** 等编码 Agent 原生、低 Token、可核验地阅读 500 页 PDF（服务端**默认 0 次外部 LLM 调用**，由宿主 Agent 自己推理，AnchorDoc 担任它的零 LLM 索引、Token 护栏与确定性校验器）：

### 同底座 Agent 实测对比：原生整本塞 PDF vs 接入 AnchorDoc MCP（`DeepSeek-V4.1-Flash`, `temp=0`, 15 份 SEC 10-K/10-Q 财报，均长 144.7 页）

| 同一个 Agent (`DeepSeek-V4.1-Flash`) | 端到端准确率 | 数值报表 / 创新题 | 逐字引文校验率 | 平均总 Prompt Token | 扣缓存后新增计费 Token |
|---|---:|---:|---:|---:|---:|
| 原生整本 PDF 塞上下文 *（450k 字符上限）* | `60.0%` | `80% / 60%` | `53.3%` | `90,824` | `72,827` |
| **⚓ 接入 AnchorDoc 零 LLM MCP** *（`0` 服务端 LLM）* | **`86.7%` (+26.7pp)** | **`100% / 100%`** | **`100.0%` (15/15)** | **`28,188` (-69.0%)** | **`5,430` (-92.5%，省 13.4 倍)** |

*（即便在 8 份 100% 全文未截断的财报上，AnchorDoc MCP 仍以 **`87.5%` vs `50.0%`** 大幅领先，直接规避超长上下文注意力衰减。）*

### 10 秒零安装接入 Claude Code / Cursor / Codex / Windsurf（已上架 MCP 官方注册表：`io.github.ryanvii/anchordoc`）

直接使用 `uvx` 一行免安装启动（或 `pip install anchordoc`）：

```bash
# Claude Code 一键接入
claude mcp add anchordoc -- uvx anchordoc mcp --root /path/to/your/pdfs

# Codex CLI 一键接入
codex mcp add anchordoc -- uvx anchordoc mcp --root /path/to/your/pdfs
```

或在客户端 `mcp.json`（如 Cursor `.cursor/mcp.json`、Claude `claude_desktop_config.json` 或 Windsurf/Cline 配置）中添加：

```json
{
  "mcpServers": {
    "anchordoc": {
      "command": "uvx",
      "args": ["anchordoc", "mcp", "--root", "/path/to/your/pdfs"]
    }
  }
}
```

仅暴露 4 个硬限流只读正交工具（带 `--root` 目录白名单）：`doc_outline`（L0 地图 ≤1.5k tok）、`doc_locate`（L1 零 LLM 片段定位 ≤1.2k tok）、`doc_read`（L2 最多 5 页 + `p12:L07` 稳定行锚 + 防重复阅读账本 + 原生 MCP `ImageContent`）、`doc_verify`（确定性引文反查 + AST 数学验算 + 操作数溯源）。

### 渐进式上下文工程生态（文档 + 视频双协议联动）

AnchorDoc 与姊妹项目 **🎬 [vidctx-mcp](https://github.com/ryanvii/vidctx-mcp)** 共享同一套 **“零向量库、零服务端 LLM、硬 Token 预算渐进披露”** 协议家族：

| 模态 | 开源仓库 | 渐进式协议链路 | 依赖边界 |
|---|---|---|---|
| **超长 PDF 与高风险文档** | **⚓ [AnchorDoc](https://github.com/ryanvii/AnchorDoc)** *（本仓库）* | `doc_outline` → `doc_locate` → `doc_read` → `doc_verify` | 纯 Python + Apache-2.0 `pypdfium2` |
| **超长视频与屏幕录屏** | **🎬 [vidctx-mcp](https://github.com/ryanvii/vidctx-mcp)** | `peek_video_map` → `search_video_moments` → `inspect_frame_range` | `yt-dlp` / `ffmpeg` / `RapidOCR` |

> **版本复现口径说明**：上表 `v0.6` / `v0.7` / `v0.7.1` 为各阶段冻结基准版本；当前 **`v0.8.0`** 向后兼容保留了核心检索与裁决引擎，并在其上新增了 `BundleStore`、前缀稳定 `nav` 缓存与 4 工具 MCP 服务端（`v0.8.0` 30 题实时 T7 审计在 `DeepSeek-V4.1-Flash` 复现 `85.55% ± 3.85%` E2E 与 `100.0%` 引文校验）。

完整榜单、消融实验、成本摊销分析与复现脚本见 [benchmarks/LEADERBOARD.md](benchmarks/LEADERBOARD.md)。

---

## 60 秒快速上手

```bash
pip install anchordoc

# 1. 无需任何 API Key：0.2 秒查看全文结构锚点图与印刷目录页码偏移
anchordoc outline annual_report_10k.pdf

# 2. 端到端可核验问答 + 一键导出“左结论、右原页截图”双栏单文件 HTML 报告
export ANCHORDOC_LLM_BASE=https://api.openai.com/v1
export ANCHORDOC_LLM_MODEL=gpt-4o-mini
export ANCHORDOC_LLM_KEY=sk-...

anchordoc query annual_report_10k.pdf "What is FY2023 gross profit margin?" --html report.html

# 3. 按 JSON 清单审计长 PDF（需可提取文字）
anchordoc audit submission.pdf --checklist examples/sample_checklist.json --html audit_workbench.html
```

---

## 缺证时继续找（源码示例）

第 1 页写了“完全响应”，但要求的是签收记录。运行下面的[离线示例](examples/evidence_followup.py)，比较两份只差一份凭证的合成 PDF。

```bash
python3 examples/evidence_followup.py --out results/evidence
```

| 材料 | 实际阅读页码 | 结果 |
|---|---|---|
| 证书、文字响应、签收记录齐全 | 1 → 3 | `pass`，两条要求分别对应原文 |
| 删去签收记录 | 1 | `needs_review`，明确列出仍待核实的签收记录 |

打开输出目录下的 `complete.html` 和 `missing.html` 查看原页。示例用脚本模拟模型输出，PDF 解析、页面排序、引文核对和报告生成均实际运行。用自己的文件时，可在上面的 `audit` 命令中换用[示例清单](examples/evidence_checklist.json)，并按实际要求修改企业、产品、期间和证明材料。默认每条最多补查 2 轮、合计 6 页，支持 `--max-rounds` 和 `--max-extra-pages`。任一设为 0 即关闭审查后的补查。[规则和适用范围](docs/evidence-audit.md)

在 0.11.0 中，[长目录优先保留浅层章节，长页段按预算分散取页](docs/evidence-audit.md#search-and-budgets)。疑似扫描续页会单独列出，便于人工复核。还可以用 [`period_coverage` 计算连续覆盖的完整自然月](docs/evidence-audit.md#calendar-coverage)，避免把签发日算进归属期。

0.11.0 支持[多文档联合审查和跨文件复算](docs/multi-document.md)。可分别查看[跨文件检索结果](benchmarks/COLLECTION.md)和[本地模型答错、引错页与复算拦截的实例](benchmarks/READERS.md)。

## 演进方向：证据充分性闭环（`v1.0`）

在零建索引定位与确定性复算核验之上，AnchorDoc 长期围绕一个核心技术问题演进——**证据充分性（Evidence Sufficiency）**：

> *系统如何知道自己当前拿到的上下文已经足够回答问题？又在什么时候必须多读一页（例如去年的对照表、定义调整口径的附注、或未展开的扫描附件），从而修正最初看似合理的草稿答案？*

- **截至 `v0.9.4`**：已完成零 LLM 结构锚点图、续表自动扩展、条件缺口追问（`B42`）、零 LLM 跨页附注引用缺口检测（`detect_unresolved_references`）、三值视觉门禁（`stated | derivable | absent`）以及单元格级确定性核验（`VERIFIED | PARTIALLY_VERIFIED | FAILED | UNVERIFIED`）。
- **`v0.10–0.11`** 已支持缺证时按预算补查、跨文件核验、按书签层级导航，并列出疑似扫描续页供人工复核。
- **下一阶段（`v1.0`）**：把跨页附注引用、缺对比期与口径缺口检测全面接入通用检索主循环与 MCP 工具链，在任意 100–600 页真实长文档上实现端到端“拿不全就继续找，找全了再给可核对结论”的闭环阅读。

---

## 开源协议与引用

本项目采用商业友好的 **Apache-2.0** 协议（主包零 AGPL 强依赖）。如果本项目对你的研究或工程有帮助，欢迎通过 [CITATION.cff](CITATION.cff) 或 Zenodo DOI（`10.5281/zenodo.24453580`）引用：

```bibtex
@software{wu2026anchordoc,
  author  = {Wu, HuiYang},
  title   = {AnchorDoc: Zero-Index-Cost Long-Document Context Engineering with Falsifiable Evidence Chains},
  year    = {2026},
  version = {0.12.0},
  doi     = {10.5281/zenodo.24453580},
  url     = {https://github.com/ryanvii/AnchorDoc},
  license = {Apache-2.0}
}
```
