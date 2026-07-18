# Lithium Battery Research

A lithium-battery research workflow layer built on Nature Skills: it turns ambiguous scientific questions into reproducible search plans, domain screening, journal-range policy, and comparable evidence.

General upstream capabilities handle scholarly access, Chrome/CDP, full-text downloading, citation foundations, and document reading. This plugin owns the lithium-specific decisions: cell/module/pack scope, materials/thermal-management/BMS routes, inclusion boundaries, journal-profile governance, seed recall, the Finder paper list, and the Reader evidence structure. If removing the lithium configuration leaves a capability essentially unchanged, that capability belongs upstream rather than in a second local implementation. See [Product Boundary](docs/product-boundary.md).

This repository is also a Codex marketplace. One installation provides five focused Skills:

- `finder`: clarify ambiguous research boundaries, choose source coverage and journal range, run reproducible quick, enhanced, or systematic searches, check seed recall, and create a versioned paper list.
- `citation`: map manuscript claims to metadata-grounded citation candidates and export RIS, EndNote, or Zotero RDF.
- `downloader`: prepare Finder include records for lawful OA or user-authorized access, require an explicit gate for the experimental Chrome/CDP backend, and provide quick manual handoff when automation is unsuitable.
- `reader`: combine Nature Reader source mapping and full-paper views with lithium-battery conditions, evidence maturity, and comparison gates.
- `tracker`: provide a researcher-facing literature radar over deterministic incremental state and source-failure-aware updates.

`writing-assistant` remains outside v0.4.6. The plugin never asks Codex to retain institutional credentials, export browser secrets, or bypass paywalls.

## Install

```bash
codex plugin marketplace add skyswordw/lithium-battery-research
codex plugin add lithium-battery-research@lithium-battery-research
```

Start a new Codex thread after installation so the Skills are loaded.

## Example Requests

```text
Help me clarify the scope before finding Research Articles on low-temperature lithium-ion battery heating from the last five calendar years.

Give me a quick orientation, but first show the primary discovery source, metadata-verification source, journal range, coverage limitation, and expected cost.

Run an enhanced search, confirm the scope first, and explain why any seed paper is missing.

Create a reproducible systematic search plan for pack-level low-temperature heating experiments; accept my WoS or Scopus export and disclose any remaining coverage limits.

Review the default journal range for my battery thermal-management project, add journals my group follows, and use the result only for ranking.

I already have a compatible local CDP proxy. Use the experimental Downloader backend for these Finder includes, and stop for manual handoff at any login or verification page.

Read the PDFs in this Finder result and compare their models, evidence, and limitations.

Track this search every month and report only newly included papers.
```

## Journal Range

The bundled profile is a flat set of 51 journals called the "default priority journal range for lithium-battery research." It is a static, general starting point, not an official or automatically current Top ranking. Finder recommends reviewing it before first project use, but review is optional and never blocks an ordinary quick search.

Researchers can keep, prioritize, remove, defer, or add journals; import and export a group list; and save the result under the current research project. An unreviewed or partially reviewed range can affect ordering only. Hard filtering is available only after every journal identity and decision has been reviewed with no pending items. Journal priority is not paper quality or evidence strength, and removing a journal in ranking-only mode does not guarantee its papers will be absent from discovery results.

```bash
python3 plugins/lithium-battery-research/skills/finder/scripts/finder.py journals init
python3 plugins/lithium-battery-research/skills/finder/scripts/finder.py journals review
python3 plugins/lithium-battery-research/skills/finder/scripts/finder.py journals preview
python3 plugins/lithium-battery-research/skills/finder/scripts/finder.py journals apply --confirm
```

Legacy `core-top`, `core-engineering`, `strict-only`, and `strict-and-supplement` profiles remain readable for existing runs, including the historical 43+8 snapshot. New projects do not recreate that two-tier split. Historical warning-list matches and retracted papers remain independent hard exclusions. Review, Perspective, Editorial, and Conference Paper records are excluded by default.

## Sources And Coverage

- Quick orientation: OpenAlex is the primary discovery source; Crossref verifies metadata and becomes fallback discovery only if the primary source fails. Semantic Scholar is disabled and WoS/Scopus are unprovided unless configured. This is not a systematic-completeness claim.
- Enhanced discovery: OpenAlex and Semantic Scholar act as independent discovery sources; Crossref remains verification/fallback, with optional seeds and citation expansion.
- Systematic work: use enhanced public sources and preserve per-source additions, failures, seeds, and stopping reasons; WoS/Scopus are user-supplied imports, not online login searches. Without those exports, results are reported as a limited systematic search.
- Imports: CSV, TSV, RIS, BibTeX, WoS, and Scopus exports.
- Full text: Downloader prepares lawful OA and user-authorized files through a compatible local Chrome/CDP proxy. The external backend is experimental because its authoritative source, fixed commit, license, and reproducible installation path have not been confirmed; every run requires `--experimental-cdp`. Login, CAPTCHA, robot, Turnstile, slider, WAF, Cloudflare, HTTP 202, and HTTP 403 states stop automatic interaction and leave the tab open for manual handoff.
- Runtime dependency for the experimental path: Node.js 22+, Python 3, Chrome remote debugging, and an already installed compatible local CDP proxy. The plugin does not install an unverified proxy.
- Browser cookies, passwords, tokens, Authorization headers, and local storage are not read or exported by the plugin.

## Validate

```bash
./scripts/test.sh
```

The test suite covers Search Protocol 1.2 plus 1.0/1.1 compatibility, Finder schema v2, scope and cost gates, journal profiles, source roles, pinned Nature workflows, Reader source and task routing, lithium-battery evidence fields, Radar profile/state behavior, Nature Downloader, citation exports, and release structure.

## 中文说明

这是一个建立在 Nature Skills 通用能力之上的锂电科研工作流，覆盖论文检索整理、引文候选、合法全文获取、全文证据阅读和增量跟踪。通用上游负责数据库访问、Chrome/CDP、全文下载、通用引用和文档读取；本插件负责锂电问题建模、cell/module/pack 层级、材料/热管理/BMS 路由、纳排边界、期刊范围治理、种子召回、Finder 论文清单和 Reader 证据结构。

Finder 会先展示研究目的、期刊范围、来源角色、查全限制、精确年份和执行成本；未经确认不会检索，也不会自动串联其他 Skill。新任务默认采用平级的“锂电研究默认重点期刊范围”，仅影响排序，避免仅因不在 51 本范围中而漏掉新工程研究。首次使用会建议审核，但可以跳过。用户可按项目保留、优先关注、移出、待定或增加期刊，也可导入导出已有名单；只有全部审核且没有待定项时才允许硬筛选。完成后交付论文清单、文献筛选记录、纳入论文和待确认论文，并分别询问是否查漏、收紧范围、获取全文、结构化阅读或补充引用。

内置期刊分区仅标记为候选配置，不替代用户通过正式渠道核验中科院分区。Downloader 可通过兼容的本地 Chrome/CDP 代理准备开放获取或用户已授权的全文，但该外部后端尚未确认权威来源、固定提交、许可证和可复现安装方式，因此属于实验能力，每次运行都必须显式添加 `--experimental-cdp`。遇到登录、CAPTCHA、人机检查、Turnstile、滑块、WAF、Cloudflare、HTTP 202 或 HTTP 403 时立即停止自动交互并保留标签页。用户可将手动下载的 PDF 附加到聊天或提供本地路径，由 Reader 直接读取。Finder 适配层只生成最小全文文件对应表，Reader 再消费成功文件。插件不会读取或导出账号、Cookie、Token、Authorization 或浏览器存储。

## License

Apache-2.0. The adapted `citation` Skill retains attribution to the upstream `nature-citation` implementation in [`THIRD_PARTY_NOTICES.md`](plugins/lithium-battery-research/THIRD_PARTY_NOTICES.md).
