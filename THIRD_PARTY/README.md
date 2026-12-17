# Restore attribution

This module uses local adaptations and does not import or download any of these packages at runtime. Upstream versions used for comparison and implementation follow.

| Upstream and pinned commit | Material and changes | Notice |
| --- | --- | --- |
| [pdf2docx](https://github.com/ArtifexSoftware/pdf2docx/tree/3e1c2319d6a3fbf2ae4d46c3ab734b7fc87bd9b4) | TablesConstructor.stream_tables and inner borders informed stream.py. Independent numeric grid implementation using digit positions, exact glyph ownership and source references. | [MIT](pdf2docx.txt) |
| [pdf2docx-healer](https://github.com/kunalgoesbyken/pdf2docx-healer/tree/69766abad9d676ce7175281a275edc18f36379ee) | flow.py adapts flow_layout._gutters and _parallel, flow_text.join_decision and flow_lists.parse_marker. Modified thresholds and column validation, conservative vocabulary checks, literal list markers. | [MIT](pdf2docx-healer.txt) |
| [ExactDoc](https://github.com/ebt55/exactdoc/tree/5e680d6b7b87f4120252b22f28cad3d197be4dd1) | verification.py adapts refine._align. Uses a monotonic chain of unique block prefixes across reflowed pages, comparing two local render candidates. Modified by AnchorDoc. Copyright 2026 Ebin Babu Thomas. | [Apache-2.0](exactdoc.txt) |

The upstream projects do not endorse the adaptations. The benchmark runs upstream code in separate processes. Data files, third-party renderers and their licenses are independent of these source notices.
