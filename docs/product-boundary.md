# Product Boundary

Lithium Battery Research is a domain research workflow built on Nature Skills, not a separate rewrite of general academic infrastructure.

## Responsibility Split

| Layer | Owns |
|---|---|
| Nature Skills and other pinned upstream components | Scholarly-source access patterns, Chrome/CDP operation, lawful full-text downloading, general citation foundations, and document-reading infrastructure |
| Lithium Battery Research | Battery research-question modeling, cell/module/pack scope, materials/thermal-management/BMS routing, inclusion and exclusion boundaries, journal-range governance, seed recall, Finder paper-list contracts, and Reader evidence structures |

Downloader remains the pinned Nature Downloader implementation with only thin Finder, Reader, preflight, and IEEE routing adapters. Reader uses pinned Nature Reader workflows for source handling and readable full-paper views while retaining one local evidence engine. The literature Radar uses Nature Pipeline's neutral research workflow ideas over the existing deterministic Tracker state engine; it does not vendor a second scheduler, delivery system, or archive.

## Deletion Test

Apply this test before adding or retaining infrastructure:

> If deleting the lithium-specific configuration leaves the behavior essentially unchanged, the capability is general infrastructure and should not be maintained again in this plugin.

Domain configuration is justified when it changes scientific decisions, such as system-level scope, intervention routes, adjacent-strategy exclusions, candidate journal profiles, warning policy, seed recall, or evidence comparison. Browser engines, generic download state machines, generic citation-file conversion, and generic document parsing belong upstream whenever a mature pinned component already provides them.

## Scientific Claims

- A journal-profile tier controls scope or ranking; it does not establish paper quality or evidence strength.
- The bundled 2025 zone labels are static candidates, not official current rankings or institutional verification.
- Public-source searching cannot claim complete recall merely because more than one API participated.
- Crossref metadata verification is not an independent discovery contribution unless it actually runs as fallback discovery and adds new records.
- A systematic workflow without requested commercial-database imports is reported with limitations.

## Research Deliverables

Researcher-facing language uses 论文清单, 文献筛选记录, 纳入论文, 待确认论文, 全文文件对应表, and 全文获取记录. Internal filenames and schema identifiers remain stable so Finder, Downloader, Reader, and Tracker can interoperate.

Finder authorizes only retrieval and screening. Full-text acquisition, structured reading, citation work, and any scheduled Radar or downstream action each require a separate user choice.
