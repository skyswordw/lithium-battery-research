# Lithium Battery Research

A neutral, human-in-the-loop Codex plugin for traceable lithium-battery literature workflows.

This repository is also a Codex marketplace. One installation provides five focused Skills:

- `finder`: plan reproducible quick or confirmed systematic searches, screen topic relevance and publication quality, check seed recall, deduplicate records, and create a versioned paper ledger.
- `citation`: map manuscript claims to metadata-grounded citation candidates and export RIS, EndNote, or Zotero RDF.
- `downloader`: acquire and verify lawful OA PDFs, manage auditable manual access tasks, and import researcher-obtained files without retaining sessions or credentials.
- `reader`: read available PDFs with a fixed evidence framework and build claim-linked paper comparisons.
- `tracker`: maintain incremental literature state and generate weekly or monthly delta reports.

`writing-assistant` remains outside v0.3. The plugin never stores credentials, bypasses paywalls, or attempts to defeat CAPTCHA and anti-automation challenges.

## Install

```bash
codex plugin marketplace add skyswordw/lithium-battery-research
codex plugin add lithium-battery-research@lithium-battery-research
```

Start a new Codex thread after installation so the Skills are loaded.

## Example Requests

```text
Find Research Articles on low-temperature lithium-ion battery heating from 2021 to 2026.

Run a systematic search, confirm the scope first, and explain why any seed paper is missing.

Create a reproducible search protocol for pack-level low-temperature heating experiments before searching.

Screen this WoS export against the strict journal pool and create a download queue.

Acquire the lawful full texts in this Finder result and prepare manual tasks for the rest.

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
- Full text: Downloader validates lawful OA PDFs and imported files; institution-only or access-controlled items remain auditable manual tasks.
- No browser credentials, cookies, API keys, or institutional login state are stored by the plugin.

## Validate

```bash
./scripts/test.sh
```

The test suite covers Search Protocol 1.0, Finder schema v2, relevance and quality gates, source retries and protocol-scoped checkpoints, citation expansion, the HTML review page, Downloader, citation exports, Reader evidence gates, Tracker state, release structure, and privacy checks.

## 中文说明

这是一个面向锂电研究场景的中性 Codex 插件集合，覆盖论文检索整理、引文候选、合法全文获取、全文证据阅读和增量跟踪。Finder 先把研究边界固化为可复现的检索协议，再执行快速检索或确认后的系统检索，并用版本化论文台账记录来源、主题相关性、筛选理由、访问状态和人工复核项。

内置期刊分区仅标记为候选配置，不替代用户通过正式渠道核验中科院分区。Downloader 只自动获取合法开放获取全文；需要机构授权或遇到访问控制的论文进入人工任务，不保存账号、Cookie 或访问凭据，也不会绕过验证码和出版社反自动化机制。

## License

Apache-2.0. The adapted `citation` Skill retains attribution to the upstream `nature-citation` implementation in [`THIRD_PARTY_NOTICES.md`](plugins/lithium-battery-research/THIRD_PARTY_NOTICES.md).
