# Evidence Policy

## Evidence Scopes

| Scope | May support | Must not support |
|---|---|---|
| `metadata` | Title, authors, DOI, journal, year, file identity | Scientific findings, methods, performance, causality, novelty |
| `abstract` | Claims stated in the abstract | Unreported conditions, detailed methods, figure-level comparisons, limitations not stated there |
| `full_text` | Claims verified in inspected sections, figures, tables, or supplements | Content outside the inspected material |

Reader records use `abstract` and `full_text` for scientific claims. Bibliographic metadata stays in the record metadata fields and does not become a framework claim.

## Support Labels

- `direct`: the source explicitly states or demonstrates the claim.
- `inferred`: the claim is a conservative interpretation of reported material. Explain the inference and use medium or low confidence.
- `contradictory`: the source conflicts with the proposed statement or another paper.

Do not convert an absent detail into a claim. Put it in the dimension's `unknowns` list.

## Locators

Use at least one source locator for every claim:

- `section`: section heading, or `Abstract` for abstract-only evidence;
- `page`: printed or PDF page label;
- `figure`, `table`, or `supplement`: exact identifier.

Use the smallest locator that lets another reader find the evidence. A short excerpt is optional and should remain limited to what is necessary for checking.

Schema `1.1` adds canonical source-map IDs. Use `S`, `C`, `F`, or `T` IDs for new claims and every reported or derived domain value. The legacy locator object remains accepted for schema `1.0` compatibility and existing workflows.

## Domain Values

Battery context, system context, test conditions, intervention, model validation, outcomes, and evidence maturity use explicit value objects. Keep reported values verbatim with their units. Label calculations `derived`, include the formula, and cite the source inputs. Use `not-reported` or `not-applicable` rather than filling gaps from battery-domain expectations.

Comparisons must state comparability. Chemistry, form factor, system level, temperature, protocol, C-rate, state of charge, aging state, metric definition, or validation design can make conditions incompatible. Do not rank incompatible studies.

## Nine Dimensions

- `problem`: research problem, boundary, and motivation actually addressed.
- `representation`: physical, electrochemical, thermal, statistical, or learned representation.
- `input_output`: model or experiment inputs, controlled variables, outputs, and targets.
- `objective`: optimization objective, hypothesis, research question, or evaluation target.
- `computation`: algorithms, solvers, estimation, simulation, training, or processing steps.
- `data`: cell chemistry, samples, operating conditions, datasets, splits, and measurement setup.
- `evidence`: experiments, baselines, metrics, uncertainty, ablations, and robustness checks.
- `delta`: supported difference from prior methods or baselines; do not restate promotional novelty language uncritically.
- `limitation`: stated limitations plus carefully labeled constraints visible from the study design.

## Reading Status

- `pending`: PDF is available but reading has not started.
- `partial`: only part of the paper or only abstract-level material was inspected.
- `complete`: the available full text was inspected and all nine dimensions are resolved or explicitly marked unknown.
- `blocked`: the PDF is missing, invalid, unreadable, or access is unavailable.
