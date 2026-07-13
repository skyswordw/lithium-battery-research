#!/usr/bin/env python3
"""Generate a deterministic, single-file review page for a Finder v2 ledger."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import html
import json
from pathlib import Path
import re
from typing import Mapping, Sequence

try:
    from . import finder_schema
except ImportError:
    import finder_schema


DEFAULT_OUTPUT_NAME = "09-candidate-review.html"
REVIEW_DECISION_FIELDS = ("record_id", "decision", "reason")


@dataclass(frozen=True)
class Ledger:
    """A validated schema v2 paper ledger with its CSV column order intact."""

    fields: tuple[str, ...]
    rows: tuple[dict[str, str], ...]


def _contract_error(row_number: int, issues: Sequence[finder_schema.ContractIssue]) -> str:
    details = "; ".join(f"{issue.field}: {issue.code}" for issue in issues)
    return f"ledger row {row_number} violates schema v2: {details}"


def _validate_ledger(ledger: Ledger) -> None:
    expected = tuple(finder_schema.LEDGER_FIELDS)
    if ledger.fields != expected:
        raise ValueError("ledger header does not match the schema v2 field order")

    seen_ids: set[str] = set()
    for row_number, row in enumerate(ledger.rows, start=2):
        issues = finder_schema.validate_ledger_row(row)
        if issues:
            raise ValueError(_contract_error(row_number, issues))
        record_id = row["record_id"]
        if record_id in seen_ids:
            raise ValueError(f"duplicate record_id in ledger: {record_id}")
        seen_ids.add(record_id)


def read_ledger(path: str | Path) -> Ledger:
    """Read and validate a complete schema v2 CSV ledger."""

    ledger_path = Path(path)
    with ledger_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("ledger header is missing")
        fields = tuple(reader.fieldnames)
        expected = tuple(finder_schema.LEDGER_FIELDS)
        if fields != expected:
            raise ValueError("ledger header does not match the schema v2 field order")
        rows = tuple(
            {field: str(value or "") for field, value in row.items()}
            for row in reader
        )

    ledger = Ledger(fields=fields, rows=rows)
    _validate_ledger(ledger)
    return ledger


def _script_safe_json(value: Mapping[str, object]) -> str:
    """Serialize JSON without permitting an HTML parser to close its script tag."""

    serialized = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return (
        serialized.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def render_review_html(ledger: Ledger, *, title: str = "Candidate paper review") -> str:
    """Render a validated ledger as a self-contained offline review page."""

    _validate_ledger(ledger)
    safe_title = html.escape(str(title), quote=True)
    payload = _script_safe_json({"fields": ledger.fields, "rows": ledger.rows})
    replacements = {"PAGE_TITLE": safe_title, "LEDGER_DATA": payload}
    return re.sub(
        r"__(PAGE_TITLE|LEDGER_DATA)__",
        lambda match: replacements[match.group(1)],
        _PAGE_TEMPLATE,
    )


def generate_review_html(
    ledger_path: str | Path,
    output_path: str | Path | None = None,
    *,
    title: str = "Candidate paper review",
) -> Path:
    """Read a ledger and write its deterministic offline review page."""

    source = Path(ledger_path)
    destination = Path(output_path) if output_path else source.with_name(DEFAULT_OUTPUT_NAME)
    page = render_review_html(read_ledger(source), title=title)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(page, encoding="utf-8", newline="\n")
    return destination


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate an offline candidate-paper review page from a Finder v2 ledger."
    )
    parser.add_argument("ledger", type=Path, help="schema v2 02-paper-ledger.csv")
    parser.add_argument("--output", type=Path, help=f"HTML path (default: {DEFAULT_OUTPUT_NAME})")
    parser.add_argument("--title", default="Candidate paper review", help="page title")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    generate_review_html(args.ledger, args.output, title=args.title)
    return 0


_PAGE_TEMPLATE = r'''<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" href="data:,">
  <title>__PAGE_TITLE__</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #18201d;
      --muted: #59645f;
      --line: #d9dfdc;
      --paper: #ffffff;
      --wash: #f4f6f5;
      --green: #16643f;
      --amber: #8a5a00;
      --red: #a12a2a;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--wash); color: var(--ink); }
    header { border-bottom: 1px solid var(--line); background: var(--paper); }
    .shell { width: min(1180px, calc(100% - 32px)); margin: 0 auto; }
    header .shell { padding: 26px 0 20px; }
    h1 { margin: 0; font-size: clamp(1.5rem, 4vw, 2.25rem); letter-spacing: 0; }
    .summary { margin: 8px 0 0; color: var(--muted); }
    .toolbar { padding: 18px 0; border-bottom: 1px solid var(--line); background: var(--paper); }
    .filters { display: grid; grid-template-columns: repeat(5, minmax(130px, 1fr)); gap: 10px; }
    label { display: grid; gap: 5px; color: var(--muted); font-size: .78rem; font-weight: 700; }
    select, button, input[type="text"] {
      min-height: 38px; border: 1px solid #bfc8c3; border-radius: 5px; background: var(--paper);
      color: var(--ink); font: inherit;
    }
    select { width: 100%; padding: 6px 30px 6px 9px; }
    input[type="text"] { width: 100%; padding: 6px 9px; }
    button { padding: 7px 11px; cursor: pointer; }
    button:hover { border-color: var(--green); }
    button:focus-visible, select:focus-visible, input:focus-visible { outline: 3px solid #92c8aa; outline-offset: 1px; }
    .actions { display: flex; align-items: end; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
    .actions label { min-width: 180px; }
    .primary { background: var(--green); border-color: var(--green); color: white; }
    main { padding: 20px 0 48px; }
    .paper-list { display: grid; gap: 10px; }
    .paper {
      display: grid; grid-template-columns: 34px minmax(0, 1fr); gap: 10px; padding: 16px;
      border: 1px solid var(--line); border-radius: 6px; background: var(--paper);
    }
    .paper input { width: 18px; height: 18px; margin-top: 3px; accent-color: var(--green); }
    .paper h2 { margin: 0; font-size: 1rem; line-height: 1.4; letter-spacing: 0; }
    .meta, .tags { display: flex; flex-wrap: wrap; gap: 6px 12px; margin-top: 8px; color: var(--muted); font-size: .82rem; }
    .tag { padding: 2px 6px; border: 1px solid var(--line); border-radius: 4px; background: #f8faf9; }
    .abstract { margin: 12px 0 0; line-height: 1.55; white-space: pre-wrap; }
    .reason { margin: 10px 0 0; padding-left: 10px; border-left: 3px solid var(--amber); color: #5d450f; }
    .adjudication { display: grid; grid-template-columns: minmax(160px, 220px) minmax(240px, 1fr); gap: 10px; margin-top: 12px; }
    .decision { font-weight: 700; }
    .decision.include { color: var(--green); }
    .decision.exclude { color: var(--red); }
    .decision.human-review { color: var(--amber); }
    .empty { padding: 36px 0; color: var(--muted); text-align: center; }
    @media (max-width: 780px) {
      .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .filters label:last-child { grid-column: 1 / -1; }
      .shell { width: min(100% - 20px, 1180px); }
    }
    @media (max-width: 440px) {
      .filters { grid-template-columns: 1fr; }
      .filters label:last-child { grid-column: auto; }
      .paper { padding: 12px; }
      .adjudication { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div class="shell">
      <h1>__PAGE_TITLE__</h1>
      <p class="summary" id="summary" aria-live="polite"></p>
    </div>
  </header>
  <section class="toolbar" aria-label="Review controls">
    <div class="shell">
      <div class="filters">
        <label>Year<select id="year-filter"><option value="">All years</option></select></label>
        <label>Journal<select id="journal-filter"><option value="">All journals</option></select></label>
        <label>Topic<select id="topic-filter"><option value="">All topics</option></select></label>
        <label>Relevance<select id="relevance-filter"><option value="">All relevance</option></select></label>
        <label>Decision<select id="decision-filter"><option value="">All decisions</option></select></label>
      </div>
      <div class="actions">
        <button type="button" id="select-visible">Select visible</button>
        <button type="button" id="clear-selection">Clear selection</button>
        <label>Export scope
          <select id="export-scope">
            <option value="visible">Filtered results</option>
            <option value="selected">Selected papers</option>
          </select>
        </label>
        <button type="button" class="primary" data-format="csv">Export CSV</button>
        <button type="button" data-format="ris">Export RIS</button>
        <button type="button" data-format="bibtex">Export BibTeX</button>
        <button type="button" data-format="decisions">Export review decisions</button>
      </div>
    </div>
  </section>
  <main class="shell">
    <div id="paper-list" class="paper-list"></div>
    <p id="empty" class="empty" hidden>No papers match the current filters.</p>
  </main>
  <script type="application/json" id="ledger-data">__LEDGER_DATA__</script>
  <script>
  'use strict';
  const ledger = JSON.parse(document.getElementById('ledger-data').textContent);
  const rows = ledger.rows;
  const fields = ledger.fields;
  const selected = new Set();
  const decisionEdits = new Map();
  let visibleRows = rows.slice();
  const filters = {
    year: document.getElementById('year-filter'),
    journal: document.getElementById('journal-filter'),
    topic: document.getElementById('topic-filter'),
    relevance: document.getElementById('relevance-filter'),
    decision: document.getElementById('decision-filter')
  };
  const list = document.getElementById('paper-list');
  const empty = document.getElementById('empty');
  const summary = document.getElementById('summary');

  function splitList(value) {
    return String(value || '').split(';').map(item => item.trim()).filter(Boolean);
  }

  function addOption(select, value) {
    const option = document.createElement('option');
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  }

  function uniqueValues(field) {
    return [...new Set(rows.map(row => row[field]).filter(Boolean))]
      .sort((left, right) => left.localeCompare(right));
  }

  function initializeFilters() {
    uniqueValues('year').sort((left, right) => right.localeCompare(left))
      .forEach(value => addOption(filters.year, value));
    uniqueValues('journal').forEach(value => addOption(filters.journal, value));
    [...new Set(rows.flatMap(row => splitList(row.topic_tags)))]
      .sort((left, right) => left.localeCompare(right))
      .forEach(value => addOption(filters.topic, value));
    ['high', 'medium', 'low', 'unclear']
      .filter(value => rows.some(row => row.topic_relevance === value))
      .forEach(value => addOption(filters.relevance, value));
    ['include', 'exclude', 'human-review']
      .filter(value => rows.some(row => row.decision === value))
      .forEach(value => addOption(filters.decision, value));
  }

  function appendText(parent, tag, text, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text;
    parent.appendChild(node);
    return node;
  }

  function renderPaper(row) {
    const article = document.createElement('article');
    article.className = 'paper';
    article.dataset.recordId = row.record_id;

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = selected.has(row.record_id);
    checkbox.setAttribute('aria-label', `Keep ${row.title}`);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) selected.add(row.record_id);
      else selected.delete(row.record_id);
      updateSummary();
    });
    article.appendChild(checkbox);

    const content = document.createElement('div');
    appendText(content, 'h2', row.title);
    const metadata = document.createElement('div');
    metadata.className = 'meta';
    [row.year, row.journal, row.doi ? `DOI ${row.doi}` : '', row.topic_relevance]
      .filter(Boolean).forEach(value => appendText(metadata, 'span', value));
    appendText(metadata, 'span', row.decision, `decision ${row.decision}`);
    content.appendChild(metadata);

    const tagList = document.createElement('div');
    tagList.className = 'tags';
    splitList(row.topic_tags).forEach(value => appendText(tagList, 'span', value, 'tag'));
    if (tagList.childNodes.length) content.appendChild(tagList);
    appendText(content, 'p', row.abstract || 'Abstract unavailable.', 'abstract');
    if (row.decision_reason) appendText(content, 'p', row.decision_reason, 'reason');

    if (row.decision === 'human-review') {
      const adjudication = document.createElement('div');
      adjudication.className = 'adjudication';
      const decisionLabel = document.createElement('label');
      decisionLabel.textContent = 'Review decision';
      const decision = document.createElement('select');
      decision.dataset.reviewDecision = row.record_id;
      ['include', 'exclude', 'human-review'].forEach(value => {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        option.selected = value === row.decision;
        decision.appendChild(option);
      });
      decisionLabel.appendChild(decision);
      const reasonLabel = document.createElement('label');
      reasonLabel.textContent = 'Decision reason';
      const reason = document.createElement('input');
      reason.type = 'text';
      reason.value = row.decision_reason || '';
      reason.dataset.reviewReason = row.record_id;
      reasonLabel.appendChild(reason);
      const recordEdit = () => {
        decisionEdits.set(row.record_id, {
          record_id: row.record_id,
          decision: decision.value,
          reason: reason.value.trim()
        });
        updateSummary();
      };
      decision.addEventListener('change', recordEdit);
      reason.addEventListener('input', recordEdit);
      adjudication.append(decisionLabel, reasonLabel);
      content.appendChild(adjudication);
    }
    article.appendChild(content);
    return article;
  }

  function updateSummary() {
    summary.textContent = `${visibleRows.length} of ${rows.length} papers shown · ${selected.size} selected · ${decisionEdits.size} decisions edited`;
  }

  function applyFilters() {
    visibleRows = rows.filter(row =>
      (!filters.year.value || row.year === filters.year.value) &&
      (!filters.journal.value || row.journal === filters.journal.value) &&
      (!filters.topic.value || splitList(row.topic_tags).includes(filters.topic.value)) &&
      (!filters.relevance.value || row.topic_relevance === filters.relevance.value) &&
      (!filters.decision.value || row.decision === filters.decision.value)
    );
    list.replaceChildren(...visibleRows.map(renderPaper));
    empty.hidden = visibleRows.length !== 0;
    updateSummary();
  }

  function csvCell(value) {
    return `"${String(value || '').replaceAll('"', '""')}"`;
  }

  function exportCsv(rows) {
    return [fields.map(csvCell).join(','), ...rows.map(row =>
      fields.map(field => csvCell(row[field])).join(','))].join('\r\n') + '\r\n';
  }

  function exportDecisions() {
    const decisionFields = ['record_id', 'decision', 'reason'];
    const edits = [...decisionEdits.values()].sort((left, right) =>
      left.record_id.localeCompare(right.record_id));
    return [decisionFields.map(csvCell).join(','), ...edits.map(row =>
      decisionFields.map(field => csvCell(row[field])).join(','))].join('\r\n') + '\r\n';
  }

  function risText(value) {
    return String(value || '').replace(/[\r\n]+/g, ' ').trim();
  }

  function exportRis(rows) {
    return rows.map(row => {
      const lines = ['TY  - JOUR', `TI  - ${risText(row.title)}`];
      splitList(row.authors).forEach(author => lines.push(`AU  - ${risText(author)}`));
      if (row.year) lines.push(`PY  - ${risText(row.year)}`);
      if (row.journal) lines.push(`JO  - ${risText(row.journal)}`);
      if (row.doi) lines.push(`DO  - ${risText(row.doi)}`);
      if (row.abstract) lines.push(`AB  - ${risText(row.abstract)}`);
      splitList(row.topic_tags).forEach(tag => lines.push(`KW  - ${risText(tag)}`));
      lines.push('ER  - ');
      return lines.join('\r\n');
    }).join('\r\n\r\n') + (rows.length ? '\r\n' : '');
  }

  function bibValue(value) {
    return String(value || '').replaceAll('\\', '\\\\')
      .replaceAll('{', '\\{').replaceAll('}', '\\}').replace(/[\r\n]+/g, ' ').trim();
  }

  function exportBibtex(rows) {
    const used = new Set();
    return rows.map((row, index) => {
      let key = String(row.record_id || `paper-${index + 1}`).replace(/[^A-Za-z0-9:_-]/g, '-');
      while (used.has(key)) key += '-x';
      used.add(key);
      const values = [
        ['title', row.title], ['author', splitList(row.authors).join(' and ')],
        ['journal', row.journal], ['year', row.year], ['doi', row.doi],
        ['abstract', row.abstract], ['keywords', splitList(row.topic_tags).join(', ')]
      ].filter(([, value]) => value);
      return `@article{${key},\n${values.map(([name, value]) =>
        `  ${name} = {${bibValue(value)}}`).join(',\n')}\n}`;
    }).join('\n\n') + (rows.length ? '\n' : '');
  }

  function exportRows() {
    return document.getElementById('export-scope').value === 'selected'
      ? rows.filter(row => selected.has(row.record_id))
      : visibleRows;
  }

  function downloadText(filename, value, mime) {
    const url = URL.createObjectURL(new Blob([value], {type: `${mime};charset=utf-8`}));
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
  }

  Object.values(filters).forEach(select => select.addEventListener('change', applyFilters));
  document.getElementById('select-visible').addEventListener('click', () => {
    visibleRows.forEach(row => selected.add(row.record_id));
    applyFilters();
  });
  document.getElementById('clear-selection').addEventListener('click', () => {
    selected.clear();
    applyFilters();
  });
  document.querySelectorAll('[data-format]').forEach(button => button.addEventListener('click', () => {
    const chosen = exportRows();
    if (button.dataset.format === 'csv') downloadText('paper-review.csv', exportCsv(chosen), 'text/csv');
    if (button.dataset.format === 'ris') downloadText('paper-review.ris', exportRis(chosen), 'application/x-research-info-systems');
    if (button.dataset.format === 'bibtex') downloadText('paper-review.bib', exportBibtex(chosen), 'application/x-bibtex');
    if (button.dataset.format === 'decisions') downloadText('review-decisions.csv', exportDecisions(), 'text/csv');
  }));

  initializeFilters();
  applyFilters();
  </script>
</body>
</html>
'''


if __name__ == "__main__":
    raise SystemExit(main())
