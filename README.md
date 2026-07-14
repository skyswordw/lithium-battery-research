# Lithium Battery Research

A neutral, human-in-the-loop Codex plugin for traceable lithium-battery literature workflows.

This repository is also a Codex marketplace. One installation provides five focused Skills:

- `finder`: clarify ambiguous research boundaries, plan reproducible quick or systematic searches, screen topic relevance and publication quality, check seed recall, deduplicate records, and create a versioned paper ledger.
- `citation`: map manuscript claims to metadata-grounded citation candidates and export RIS, EndNote, or Zotero RDF.
- `downloader`: acquire and verify trusted OA PDFs, route strict publisher sites to the built-in Browser, batch metadata preparation with Luna, and import browser- or researcher-obtained files without retaining sessions or credentials.
- `reader`: read available PDFs with a fixed evidence framework and build claim-linked paper comparisons.
- `tracker`: maintain incremental literature state and generate weekly or monthly delta reports.

`writing-assistant` remains outside v0.3.2. The plugin never stores credentials, bypasses paywalls, or attempts to defeat CAPTCHA and anti-automation challenges.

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

After I confirm the Finder handoff, download verified OA full texts and route IEEE or ScienceDirect papers to Browser.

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
- Full text: Downloader validates trusted OA PDFs from public metadata and Finder-confirmed URLs. IEEE, ScienceDirect, and other configured strict sites become Browser tasks without CLI publisher probing; browser downloads return through the same PDF identity and hash checks.
- No browser credentials, cookies, API keys, or institutional login state are stored by the plugin.

## Validate

```bash
./scripts/test.sh
```

The test suite covers Search Protocol 1.1 and v1.0 compatibility, Finder schema v2, scope and cost gates, source retries and protocol-scoped checkpoints, cross-Skill consent, OA resolution, strict-site Browser routing, Luna batch plans, citation exports, Reader evidence gates, Tracker state, release structure, and privacy checks.

## 中文说明

这是一个面向锂电研究场景的中性 Codex 插件集合，覆盖论文检索整理、引文候选、合法全文获取、全文证据阅读和增量跟踪。Finder 会先帮助研究人员确认真正影响检索质量的边界，再把范围固化为可复现协议；未经确认不会开始检索，也不会自动串联其他 Skill。

内置期刊分区仅标记为候选配置，不替代用户通过正式渠道核验中科院分区。Downloader 自动获取并严格验证明确合法的开放获取全文；IEEE、ScienceDirect 等严格站点直接交给当前授权的 Codex Browser 正常访问，下载后再导入校验。它不会保存账号、Cookie、Token 或访问凭据，也不会绕过验证码和出版社反自动化机制。

## License

Apache-2.0. The adapted `citation` Skill retains attribution to the upstream `nature-citation` implementation in [`THIRD_PARTY_NOTICES.md`](plugins/lithium-battery-research/THIRD_PARTY_NOTICES.md).
