# Lithium Battery Research

A neutral, human-in-the-loop Codex plugin for traceable lithium-battery literature workflows.

This repository is also a Codex marketplace. One installation provides five focused Skills:

- `finder`: clarify ambiguous research boundaries, plan reproducible quick or systematic searches, screen topic relevance and publication quality, check seed recall, deduplicate records, and create a versioned paper ledger.
- `citation`: map manuscript claims to metadata-grounded citation candidates and export RIS, EndNote, or Zotero RDF.
- `downloader`: adapt Nature Downloader to Finder include records, lawful OA access, the user's authorized Chrome/CDP session, school configuration, and Reader handoff.
- `reader`: read available PDFs with a fixed evidence framework and build claim-linked paper comparisons.
- `tracker`: maintain incremental literature state and generate weekly or monthly delta reports.

`writing-assistant` remains outside v0.4.1. The plugin never asks for credentials, exports browser secrets, or bypasses paywalls.

## Install

```bash
codex plugin marketplace add skyswordw/lithium-battery-research
codex plugin add lithium-battery-research@lithium-battery-research
```

Start a new Codex thread after installation so the Skills are loaded.

## Example Requests

```text
Help me clarify the scope before finding Research Articles on low-temperature lithium-ion battery heating from the last five calendar years.

Run a systematic search, confirm the scope first, and explain why any seed paper is missing.

Create a reproducible search protocol for pack-level low-temperature heating experiments before searching.

Screen this WoS export against the strict journal pool and create a download queue.

Download the included papers from this Finder run with Nature Downloader and my authorized Chrome session.

Read the PDFs in this Finder result and compare their models, evidence, and limitations.

Track this search every month and report only newly included papers.
```

## Journal Policy

The bundled neutral profile contains 51 active journals:

- 43 strict candidates labelled `2025-cas-major-zone-1-candidate`.
- 8 supplement candidates labelled `2025-cas-major-zone-2-candidate`.

These labels are configuration candidates, not a redistribution of the official CAS ranking table and not a claim of institutional verification. Historical CAS warning-list matches are excluded before journal-pool, date, topic, and document-type filtering. Review, Perspective, Editorial, and Conference Paper records are excluded by default.

## Data And Access

- Public discovery: OpenAlex, with optional Semantic Scholar expansion.
- DOI and metadata cross-checks: Crossref.
- Imports: CSV, TSV, RIS, BibTeX, WoS, and Scopus exports.
- Full text: the bundled Nature Downloader handles lawful OA and institution-authorized downloads through the user's Chrome session, school configuration, CDP page scanning, PDF writing, and upstream status codes.
- Runtime dependency: Node.js 22+, Python 3, Chrome remote debugging, and the separately installed `web-access-main` CDP proxy.
- Browser cookies, passwords, tokens, Authorization headers, and local storage are not read or exported by the plugin.

## Validate

```bash
./scripts/test.sh
```

The test suite covers Search Protocol 1.1 and v1.0 compatibility, Finder schema v2, scope and cost gates, the upstream Nature Downloader Node/Python tests, Finder-to-download mapping, the offline IEEE route fixture, Reader mapping consumption, citation exports, Tracker state, and release structure.

## 中文说明

这是一个面向锂电研究场景的中性 Codex 插件集合，覆盖论文检索整理、引文候选、合法全文获取、全文证据阅读和增量跟踪。Finder 会先帮助研究人员确认真正影响检索质量的边界，再把范围固化为可复现协议；未经确认不会开始检索，也不会自动串联其他 Skill。

内置期刊分区仅标记为候选配置，不替代用户通过正式渠道核验中科院分区。Downloader 以 Nature Downloader 为主体，复用用户已授权的 Chrome/CDP 会话处理开放获取、机构授权、学校配置、PDF 写入和上游状态；Finder 适配层只生成最小下载映射，Reader 再消费成功文件。插件不会读取或导出账号、Cookie、Token、Authorization 或浏览器存储。

## License

Apache-2.0. The adapted `citation` Skill retains attribution to the upstream `nature-citation` implementation in [`THIRD_PARTY_NOTICES.md`](plugins/lithium-battery-research/THIRD_PARTY_NOTICES.md).
