# 可选 PDF 还原模块的本地实验

AnchorDoc v0.12.0 引入的可选实验模块，仅处理有可用文字层的 PDF，全程无模型调用。默认 PDF 加载器、检索路径和 MCP 工具保持不变。参见[第三方代码与改动说明](../THIRD_PARTY/README.md)。

## 快速试用

从 PyPI 安装可选依赖。开发时也可在仓库根目录用 `python3 -m pip install -e ".[restore]"`。输出目录必须尚未存在。

```bash
python3 -m pip install 'anchordoc[restore]>=0.12.0'
python3 -m anchordoc.restore input.pdf output_dir
```

输出包括可编辑的 restored.docx、结构及来源数据 model.json、质量报告 report.json。输出可能包含原件全文、坐标和诊断片段，请按原件权限保管。阅读 warnings 和 audit 并核对原件。不要用来处理需要安全涂黑或隐藏内容的文件。这里没有 OCR、脱敏或脱密保证。

```python
from anchordoc import DocumentIndex
from anchordoc.restore import parse_pdf, to_document

model = parse_pdf("input.pdf")
index = DocumentIndex(to_document(model))
for table in model["blocks"]:
    for cell in table.get("cells", []):
        refs = [r for r in cell["refs"] if not r.get("repeat")]
        if len({r["page"] for r in refs}) > 1:
            print(table["id"], cell["r0"], cell["c0"], refs)
```

PDF 页码从 1 开始，坐标用 PDF 点，原点在左上角。行列索引从 0 开始。块 ID 属于本次解析，不保证跨版本稳定。单元格的 refs 可能覆盖多页。to_document 按物理页保留源文字片段，用结构标题辅助导航，不将合并内容伪装成某一页引文。单元格级检索与核验还没有接入默认流程。

## 范围与架构

从 4.3.4 的解析和 Word 渲染逻辑提取。移除了项目目录与环境开关、业务表头及填写词表、评审专属裁切恢复、双方签署模板、回单贴图区和指定章节强制分页。保留中英文断行、字符坐标、通用表格、原生 Word 对象和诊断。实验版增加相邻页边缘与表头一致性检查、编号连续判断、双栏阅读顺序、疑似遗漏无框数字列的提示及短文本页判断。比较反映整套变化，不能将所有差异归因于删除词表。

继续把来源模型放在 AnchorDoc 内部，Word 作为可选导出。领域规则在原业务项目维护。当前使用 PyMuPDF、python-docx 和 lxml，按需导入。已测试的版本为 1.28.2、1.2.0、6.1.1。原版 4.3.4 与本分支都使用默认排版，未运行可选二次平衡。

## 早期原型的同源对照

22 份本地 PDF，1,719 页，原版和实验版均完成 19 份、1,582 页。完成指程序成功返回、文件哈希核对一致且 python-docx 可重开。原版回归样本、开发样本和后续补测混合，不能外推为市场胜率。补测的 Netflix、佛罗里达卫生报告、旧金山指南和 2303.05039v2 都可重开。查看补测结果后又改过分栏段落规则，没有保留独立盲测集。

|类型|份数|原件页数|两版各自完成|观察|
|---|---:|---:|---:|---|
|国铁数字标书|5|675|5|两处济南跨页品名均保留。跨页单元格从 49 减至 45|
|其他采购文件|3|268|2|一份第 54 页包含不可见文字，整份被拒绝|
|英文财报|4|507|4|3M、Adobe 识别出表格。Amazon 与 Netflix 均漏掉无框财报表格|
|论文|4|93|4|双栏顺序有改善，竖排边注仍可能插入正文|
|调研、公共报告及指南|4|101|4|旧金山指南有 9 条图像写入告警|
|图片型演示文稿|2|75|0|两份都缺少可用文字层，需要先 OCR|

原文按物理页逐行做 NFKC 归一化，只保留字母和数字（含汉字），统计各行连续 12 字符片段，再与 Word 正文含表格的片段按出现次数求交集。19 份共同完成的文件共 1,678,718 个源片段，原版匹配 1,672,458，实验版匹配 1,672,501。均约 99.63%。该指标忽略短行、标点、数字正负号、列归属和阅读顺序，不代表整体还原准确率，尤其不能证明金额正确。

实验版顶层结构模型中 12,406 个非空单元格均具有非重复表头的来源引用，所记录矩形与有效源页相交。只验证引用格式和几何范围。整批跨页单元格从 59 减至 49，其中其他采购文件从 10 减至 4。需要人工标注真续行和错误合并后再给出准确率。原版 60 条告警，实验版 162 条，其中有 102 条来自新增的数字列漏表提示。这些提示未自动生成表格。

## 重点复核

- 济南第 90–91、91–92 页，两处跨页名称各自保留两个来源框。同一文档通过 to_document 构造了 126 张页卡。
- 合成的同列宽采购清单和评分表在原版误并。新版对不同表头、同表头远离页底、真正跨页续行都有测试。正例逐段回读 PDF 坐标框并核对文字。
- 本机 LibreOffice 渲染抽查。ACL 论文首页原版出现左右栏交织，实验版摘要按段可读。24 页原件重排为 44 页，存在断词和脚注问题。另一篇 9 页论文重排为 21 页，首页竖排版本号干扰摘要。未做 Windows Word 或逐页人工验收。
- Amazon 2019 年报第 37–41 页及 Netflix 2017 年报第 42–46 页含财务报表，两份文档转换后均为零张原生表。下一轮先用金额、正负号、单位、年度列逐格标注无框表，再考虑将结构模型用于核验。

## 复测

```bash
python3 -m pytest -q tests/test_restore.py
python3 -m benchmarks.check_restore inputs old verified
```

第二条命令读取 inputs 下的 PDF 和 old、verified 两个目录下各自的 文件名去扩展名/run/ 输出。每个输出内放一份 DOCX 及两个 JSON，缺少报告标记为未完成。逐份统计保存在 benchmarks/restore/local-summary.jsonl。原始文件、转换稿和预览均未放入 Git。

## 复杂图文第二轮

本地实验基线为 f986ee0。新版保持单栏阅读和可编辑正文。遇到 Figure、Fig. 或图加编号时，在图注上方结合可见像素、矢量路径、图片位置和栏间空白推断图框。只渲染图框，保留组合图的连线和坐标轴。图注为原生 Caption 段落，图片使用 keepNext。边缘竖排长注释移到对应源页内容的末尾，随正文重新分页。

- model.json 的图片块可用 caption_id 找到图注，合成图的 source_spans 是同一物理页 source 数组的下标。图片替代文字最多保留 4096 字符。完整文字和坐标以源索引为准。图内元素不能在 Word 里单独编辑。
- 无编号图、图注在上方、旋转页、复杂地图和文字密集的代码面板仍可能拆散。图表与网格表也可能互相误判。输出页数、双栏外观和字体不保证与原稿相同。

在同一台 Mac 上用默认配置转换 9 份合计 214 页的数字 PDF。新版及上版均完成 9 份，pdf2docx 0.5.13 完成 8 份，旅行指南在单文件 170 秒限制内未完成。两份文件的图片写入告警从 12 + 9 降至 0。源索引在新旧两版的 9 份文件上逐项一致。另测 5 份标书共 675 页，原生表总数 164、非重复表头的跨页单元格总数 45，逐份与上一轮一致。

|共同完成的 8 份，174 页|正文及表格匹配片段|占 285,103 个源片段的比例|
|---|---:|---:|
|AnchorDoc 上版|281,770|98.83%|
|AnchorDoc 新版|280,542|98.40%|
|pdf2docx 0.5.13|285,058|99.98%|

口径同上，未计图片替代文字。组合图保留了外观，也使部分图内文字退出了可编辑正文。该指标不反映阅读顺序或图形完整性。

5 份论文的三个版本均用本机 LibreOffice 渲染。新版已关联 39 组图注，渲染后在图像下方同页 30 磅范围内匹配到 39 个对应编号。此检查按文档内编号计数，不验证图内细节或完整图注，也未标注漏检总数。实看 ACL 第 7 页，旧版将图注误塞进表格，pdf2docx 的柱形方向失真，新版保留了折线与柱形图。2303.05039v2 第 6 页的十幅直方图仍按两行五列排布，表格可编辑但跨页。该论文首页 pdf2docx 更接近原双栏外观。样本参与调试，未测付费产品或 Windows Word。

逐份结果见 benchmarks/restore/figures.jsonl。old 为上版，base 为 pdf2docx，checked 为新版。输入为 inputs 下的 PDF，每个转换目录下按源文件名去扩展名建子目录，放入 restored.docx 及可用的 model.json。渲染文件放在 renders/checked 下，与源 PDF 同名。

```bash
python3 -m benchmarks.check_figure_layout inputs old base checked --renders renders
```

## 无框表、阅读顺序与本地渲染复核

基线为 a17c0d3。默认新增三项恢复，可以分别关闭。无框表用连续多行的数值末端、行名、表头和覆盖度评分。通过阈值且字符归属一致、未与图片或已有表重叠时才替换原文区域。分数为启发式指标。未通过的候选保留普通文本，部分会记录 stream_abstain。推断表不跨页拼接。跨栏标题划分阅读区间，支持不等宽双栏和三栏。英文断词依据文中词形选择是否去掉连字符。列表保留原编号并设置悬挂缩进。

可选复核只调用本机 LibreOffice。SOFFICE 可指向可执行文件。每次转换最多渲染两次，每次限时 90 秒。发生溢页、图注脱离或图片越界时尝试收紧段落和表格间距。只有溢页、空白页、数字差异、锚点缺失或歧义、顺序、图注、越界七项都不退步且至少一项改善时才采纳。数字检查比较 DOCX 与渲染结果，无法检查 PDF 原值、列归属或重复数字错位。无可用探针也不能说明内容正确。详见 report.json 的 verification。

```bash
python3 -m anchordoc.restore input.pdf restored --verify
python3 -m anchordoc.restore input.pdf control --disable tables --disable text --disable columns
```

### 对照结果

使用 [固定版本与改动说明](../THIRD_PARTY/README.md) 中的三个上游代码库。旧版和新版均用默认设置，无 OCR。Python 3.14、PyMuPDF 1.28.2、python-docx 1.2.0、LibreOfficeDev 26.8.0.0.alpha0。本机未找到可测试的商业转换器，未测 Windows Word。每个双页或单页样本超时 45 秒，能打开生成的 DOCX 计为完成。完成不代表文字可编辑。

101 个不同原件，每份取两页。84 份 FinanceBench 和 17 份 MMLongBench。对每份原件在十二等分点取候选，财报优先取数值右端对齐多的页面，其他取第二个候选，再取余下词数最多的一页。按文件名哈希顺序从未进入先前回归的文件中预留 20 份。原件散列、分组和物理页码见 [清单](../benchmarks/restore/cases.jsonl)。开发集和留出集分别有 5 和 2 个双页样本因文字层不足被 AnchorDoc 拒绝。只在五组共同完成并且有文字的样本上累计原 PDF 逐行 12 字符窗口在 Word 正文 XML 中的匹配数。口径沿用 check_restore，忽略标点及空白，按出现次数取交集。指标不反映表格正确性、整页阅读顺序或版面相似度。

|版本|开发完成 / 81|开发匹配 / 383,346|留出完成 / 20|留出匹配 / 87,227|
|---|---:|---:|---:|---:|
|旧版|76|383,191|18|87,227|
|pdf2docx 0.5.13|81|380,217|20|87,227|
|pdf2docx-healer 0.4.0 editable|81|382,238|20|87,144|
|ExactDoc 0.3.0b3|76|369,335|18|85,923|
|新版|76|383,191|18|87,227|

另测 Amazon 2019 年报第 37 至 41 页、Netflix 2017 年报第 42 至 46 页，均为物理页，各自独立转换。它们来自开发集的两个原件且参与调试。每页人工选两行。代码固定后，从留出集里另选 15 份含数值表的文档，各抽一行。后一次抽样发生在汇总过文字覆盖率之后，未据此调参。两组均不代表总体准确率。[行标注](../benchmarks/restore/rows.tsv) 用制表符分隔。严格要求一行原生 Word 表格的单元格序列与标注一致，忽略空白及行名末尾的点线。宽松时还移除空列并把单独的美元符号与右列合并。分列存放币种也可能是合理排版。日期检查另要求同一张表前方存在独立年份行，首列为空，年份顺序正确。两张权益表不参加日期检查。

|版本|开发严格 / 20|开发宽松 / 20|开发严格含年份 / 16|留出严格 / 15|留出宽松 / 15|
|---|---:|---:|---:|---:|---:|
|旧版|0|0|0|0|4|
|pdf2docx|5|18|0|0|8|
|pdf2docx-healer|0|0|0|0|1|
|ExactDoc|0|1|0|0|1|
|新版|20|20|16|4|8|

留出样本 d032 中，新版把分部损益宽表退回了正文，pdf2docx 保留了抽查行。d052 中新版正确还原应收款行，pdf2docx 在两种口径下都未命中。含百分比混排、点引线、多期宽表和多级表头仍需改进。抽查行不计近似值或表格外的文本，也未统计误建表格和误合并的总数。保留原始内容及外观与恢复可编辑单元格是不同指标。

另在 10 张开发页开启 --verify。3 张采用紧凑版，最终 8 张保持单页。Amazon 第 37 页和 Netflix 第 44 页仍有内容溢到下一页。10 张选中结果的数字计数差异均为 0，9 张仍有未定位或重复的锚点。完整文档另跑 16 份共 1,045 页，全部完成。5 份标书 675 页共 164 张原生表、45 个跨页单元格，逐份计数未变。9 份图文样本 214 页共关联 39 组图片和图注。另两份完整年报 156 页。16 份输出的 7,515 个非空单元格都有来源记录，未逐个核验坐标准确性。

### 复现

在各独立环境中安装相应版本与 python-docx、PyMuPDF。用本仓库运行下列命令，指定各环境的 Python 绝对路径。设置 SOFFICE 指向本机 LibreOffice，ExactDoc 使用默认 convert。输入原件须由运行者本地提供。run 为每份样本创建新目录。私有原件和转换结果不随仓库发布。逐份分数见 [scores.jsonl](../benchmarks/restore/scores.jsonl)。

```bash
python3 -m benchmarks.restore_benchmark runs prepare /path/to/corpus
python3 -m benchmarks.restore_benchmark runs run old --python /path/to/old/bin/python
python3 -m benchmarks.restore_benchmark runs run pdf2docx --python /path/to/pdf2docx/bin/python
python3 -m benchmarks.restore_benchmark runs run healer --python /path/to/healer/bin/python
python3 -m benchmarks.restore_benchmark runs run exact-lo --python /path/to/exactdoc/bin/python
python3 -m benchmarks.restore_benchmark runs run final
python3 -m benchmarks.restore_benchmark runs score results.jsonl
```
