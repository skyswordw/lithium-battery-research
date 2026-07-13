# Lithium Battery Research

A neutral, human-in-the-loop Codex plugin for traceable lithium-battery literature workflows.

This repository is also a Codex marketplace. One installation provides four focused Skills:

- `finder`: search or import records, screen Research Articles, deduplicate results, download lawful OA PDFs, and create an institutional download queue.
- `citation`: map manuscript claims to metadata-grounded citation candidates and export RIS, EndNote, or Zotero RDF.
- `reader`: read available PDFs with a fixed evidence framework and build claim-linked paper comparisons.
- `tracker`: maintain incremental literature state and generate weekly or monthly delta reports.

`writing-assistant` and publisher-specific institutional downloading are intentionally outside v0.1. The plugin never stores credentials, bypasses paywalls, or attempts to defeat CAPTCHA and anti-automation challenges.

## Install

```bash
codex plugin marketplace add skyswordw/lithium-battery-research
codex plugin add lithium-battery-research@lithium-battery-research
```

Start a new Codex thread after installation so the Skills are loaded.

## Example Requests

```text
Find Research Articles on low-temperature lithium-ion battery heating from 2021 to 2026.

Screen this WoS export against the strict journal pool and create a download queue.

Read the PDFs in this Finder result and compare their models, evidence, and limitations.

Track this search every month and report only newly included papers.
```

## Journal Policy

The bundled neutral profile contains 51 active journals:

- 43 strict candidates labelled `2025-cas-major-zone-1-candidate`.
- 8 supplement candidates labelled `2025-cas-major-zone-2-candidate`.

These labels are configuration candidates, not a redistribution of the official CAS ranking table and not a claim of institutional verification. Historical CAS warning-list matches are excluded before journal-pool, date, topic, and document-type filtering. Review, Perspective, Editorial, and Conference Paper records are excluded by default.

## Data And Access

- Public discovery: OpenAlex.
- DOI and metadata cross-checks: Crossref.
- Imports: CSV, TSV, RIS, BibTeX, WoS, and Scopus exports.
- Full text: lawful OA PDFs are validated before storage; institution-only items remain in a download queue.
- No browser credentials, cookies, API keys, or institutional login state are stored by the plugin.

## Validate

```bash
./scripts/test.sh
```

The test suite covers shared policy validation, Finder adapters and black-box behavior, citation exports, Reader evidence gates, Tracker state, release structure, and privacy checks.

## 中文说明

这是一个面向锂电研究场景的中性 Codex 插件集合，覆盖论文检索整理、引文候选、全文证据阅读和增量跟踪。默认只处理 Research Article，排除 Review 等非研究论文类型，并保留来源、筛选理由、访问状态和人工复核项。

内置期刊分区仅标记为候选配置，不替代用户通过正式渠道核验中科院分区。插件只自动获取合法开放获取全文；需要学校授权的论文进入下载队列，不保存账号、Cookie 或访问凭据，也不会绕过验证码和出版社反自动化机制。

## License

Apache-2.0. The adapted `citation` Skill retains attribution to the upstream `nature-citation` implementation in [`THIRD_PARTY_NOTICES.md`](plugins/lithium-battery-research/THIRD_PARTY_NOTICES.md).
