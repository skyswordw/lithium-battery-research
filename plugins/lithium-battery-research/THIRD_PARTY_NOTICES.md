# Third-Party Notices

The `citation` skill is adapted from `nature-citation` in
[`Yuan1z0825/nature-skills`](https://github.com/Yuan1z0825/nature-skills) at commit
`5d2ba1dee1c087be6de8f4a8aad4b27f04974be9`.

The upstream project is licensed under the Apache License, Version 2.0. A copy is
included at `licenses/Apache-2.0.txt`. The adapted skill replaces the upstream
Nature/CNS journal-family whitelist with this plugin's configurable journal pool.
Modified Citation source files carry an in-file notice identifying the local
adaptation.

The `downloader` skill is adapted from `nature-downloader` in
[`Yuan1z0825/nature-skills`](https://github.com/Yuan1z0825/nature-skills) at commit
`22cff091926dddd2ca54bde7d7693aba92c2c7e9`. That skill is licensed under the MIT
License; its license text is retained at `skills/downloader/LICENSE`. Local changes
and the upstream synchronization procedure are recorded in `skills/downloader/UPSTREAM.md`.

The `reader` skill incorporates the runtime workflow and source-format guidance
from `nature-reader` in the same upstream repository at commit
`3f03388dc4c183ec0acc92176fcbf3f9b504041e`. The pinned material remains under
the upstream Apache License, Version 2.0; the local Skill adds deterministic
workspace validation and lithium-battery evidence structures. Exact retained
files and local differences are recorded in `skills/reader/UPSTREAM.md`.

The researcher-facing literature radar is informed by the neutral workflow
concepts in `nature-literature-pipeline` at the same commit. The plugin does not
vendor its product-specific scheduling, messaging, archive examples, or a second
runtime. It retains the local deterministic Tracker engine and records the
adaptation boundary in `skills/tracker/UPSTREAM.md`.
