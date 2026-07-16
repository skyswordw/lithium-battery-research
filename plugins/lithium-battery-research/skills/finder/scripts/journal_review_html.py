#!/usr/bin/env python3
"""Render a deterministic, offline journal-range review page."""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
import html
import json
from pathlib import Path
import re
from typing import Mapping, Sequence


JOURNAL_FIELDS = (
    "journal",
    "issn",
    "priority",
    "active",
    "topic_tags",
    "origin",
    "decision",
)
DECISIONS = ("keep", "prefer", "remove", "pending")
DEFAULT_OUTPUT_NAME = "journal-range-review.html"


@dataclass(frozen=True)
class JournalRange:
    """Validated journal review rows in their deterministic input order."""

    fields: tuple[str, ...]
    rows: tuple[dict[str, str], ...]


def _clean(value: object) -> str:
    return " ".join(str(value or "").split())


def _validate_journals(journals: JournalRange) -> None:
    if journals.fields != JOURNAL_FIELDS:
        raise ValueError("journal review header does not match the required field order")

    seen: set[tuple[str, str]] = set()
    for line_number, row in enumerate(journals.rows, start=2):
        if set(row) != set(JOURNAL_FIELDS):
            raise ValueError(f"journal row {line_number} does not match the required fields")
        if not _clean(row["journal"]):
            raise ValueError(f"journal row {line_number} requires a journal name")
        if row["active"].casefold() not in {"true", "false"}:
            raise ValueError(f"journal row {line_number} active must be true or false")
        if row["decision"] not in DECISIONS:
            raise ValueError(
                f"journal row {line_number} decision must be one of {', '.join(DECISIONS)}"
            )
        identity = (row["journal"].casefold(), row["issn"].casefold())
        if identity in seen:
            raise ValueError(f"duplicate journal review row at line {line_number}")
        seen.add(identity)


def read_journals(path: str | Path) -> JournalRange:
    """Read the stable researcher-facing journal review CSV contract."""

    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = tuple(reader.fieldnames or ())
        if fields != JOURNAL_FIELDS:
            raise ValueError("journal review header does not match the required field order")
        rows = tuple(
            {field: _clean(row.get(field, "")) for field in JOURNAL_FIELDS}
            for row in reader
        )
    result = JournalRange(fields=fields, rows=rows)
    _validate_journals(result)
    return result


def _script_safe_json(value: Mapping[str, object]) -> str:
    """Serialize JSON without allowing an HTML parser to close the data script."""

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


def render_journal_review_html(
    journals: JournalRange,
    *,
    title: str = "期刊范围审阅",
) -> str:
    """Render a complete single-file journal review interface."""

    _validate_journals(journals)
    replacements = {
        "PAGE_TITLE": html.escape(str(title), quote=True),
        "JOURNAL_DATA": _script_safe_json(
            {"fields": journals.fields, "rows": journals.rows}
        ),
    }
    return re.sub(
        r"__(PAGE_TITLE|JOURNAL_DATA)__",
        lambda match: replacements[match.group(1)],
        _PAGE_TEMPLATE,
    )


def generate_journal_review_html(
    journal_path: str | Path,
    output_path: str | Path | None = None,
    *,
    title: str = "期刊范围审阅",
) -> Path:
    """Read a journal review CSV and write deterministic UTF-8 HTML."""

    source = Path(journal_path)
    destination = Path(output_path) if output_path else source.with_name(DEFAULT_OUTPUT_NAME)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        render_journal_review_html(read_journals(source), title=title),
        encoding="utf-8",
        newline="\n",
    )
    return destination


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a standalone offline journal-range review page."
    )
    parser.add_argument("journals", type=Path, help="journal review CSV")
    parser.add_argument("--output", type=Path, help="HTML output path")
    parser.add_argument("--title", default="期刊范围审阅", help="page title")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    generate_journal_review_html(args.journals, args.output, title=args.title)
    return 0


_PAGE_TEMPLATE = r'''<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <link rel="icon" href="data:,">
  <title>__PAGE_TITLE__</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #17201c;
      --muted: #5c6761;
      --line: #d6ddd9;
      --paper: #fff;
      --wash: #f3f5f4;
      --accent: #145c3d;
      --accent-soft: #e4f0ea;
      --warn: #845700;
      --danger: #9a3030;
      font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }
    * { box-sizing: border-box; }
    body { margin: 0; background: var(--wash); color: var(--ink); }
    button, input, select { font: inherit; }
    button, .file-button {
      min-height: 34px; padding: 6px 10px; border: 1px solid #b9c4be; border-radius: 5px;
      background: var(--paper); color: var(--ink); cursor: pointer; white-space: nowrap;
    }
    button:hover, .file-button:hover { border-color: var(--accent); }
    button:focus-visible, input:focus-visible, select:focus-visible, .file-button:focus-within {
      outline: 3px solid #8fc4a8; outline-offset: 1px;
    }
    .primary { border-color: var(--accent); background: var(--accent); color: #fff; }
    .shell { width: min(1440px, calc(100% - 32px)); margin: 0 auto; }
    header { background: var(--paper); border-bottom: 1px solid var(--line); }
    header .shell { padding: 20px 0 16px; }
    h1 { margin: 0; font-size: 1.65rem; letter-spacing: 0; }
    .lede { max-width: 920px; margin: 7px 0 0; color: var(--muted); line-height: 1.55; }
    .first-use { padding: 14px 0; background: #edf2ef; border-bottom: 1px solid var(--line); }
    .first-use strong { display: block; margin-bottom: 4px; }
    .choice-row { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 10px; }
    .toolbar {
      position: sticky; top: 0; z-index: 10; padding: 10px 0; background: rgba(255,255,255,.98);
      border-bottom: 1px solid var(--line); box-shadow: 0 2px 5px rgba(24,32,29,.06);
    }
    .filters { display: grid; grid-template-columns: minmax(220px, 2fr) repeat(3, minmax(130px, 1fr)); gap: 8px; }
    label { display: grid; gap: 4px; color: var(--muted); font-size: .75rem; font-weight: 700; }
    input[type="text"], select {
      width: 100%; min-height: 34px; padding: 5px 8px; border: 1px solid #b9c4be;
      border-radius: 5px; background: var(--paper); color: var(--ink);
    }
    .toolbar-actions { display: flex; flex-wrap: wrap; align-items: end; gap: 7px; margin-top: 8px; }
    .toolbar-actions label { min-width: 145px; }
    .file-button { display: inline-flex; align-items: center; font-size: .875rem; }
    .file-button input { position: absolute; width: 1px; height: 1px; opacity: 0; }
    .progress { margin-left: auto; color: var(--muted); font-size: .84rem; font-variant-numeric: tabular-nums; }
    main { padding: 14px 0 42px; }
    .notice { margin: 0 0 10px; color: var(--muted); font-size: .84rem; line-height: 1.5; }
    .table-wrap { overflow-x: auto; border: 1px solid var(--line); background: var(--paper); }
    table { width: 100%; min-width: 1080px; border-collapse: collapse; table-layout: fixed; font-size: .82rem; }
    th, td { padding: 7px 8px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: middle; overflow-wrap: anywhere; }
    th { position: sticky; top: 0; z-index: 1; background: #eef2f0; color: #34403a; font-size: .73rem; }
    tbody tr:last-child td { border-bottom: 0; }
    tbody tr:hover { background: #f8faf9; }
    .select-col { width: 42px; text-align: center; }
    .journal-col { width: 25%; }
    .issn-col { width: 100px; }
    .priority-col { width: 105px; }
    .topic-col { width: 18%; }
    .origin-col { width: 110px; }
    .status-col { width: 110px; }
    .decision-col { width: 330px; }
    .journal-name { font-weight: 700; }
    .subtle { color: var(--muted); }
    .segments { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .segments button { min-width: 0; min-height: 30px; padding: 4px 5px; border-radius: 0; font-size: .76rem; }
    .segments button:first-child { border-radius: 4px 0 0 4px; }
    .segments button:last-child { border-radius: 0 4px 4px 0; }
    .segments button + button { border-left: 0; }
    .segments button[aria-pressed="true"] { background: var(--accent-soft); color: #0d5134; font-weight: 800; }
    .segments button[data-decision="remove"][aria-pressed="true"] { background: #f8e5e5; color: var(--danger); }
    .segments button[data-decision="pending"][aria-pressed="true"] { background: #f7edd7; color: var(--warn); }
    .reason-input { margin-top: 5px; min-height: 29px !important; font-size: .76rem !important; }
    .empty { padding: 30px; text-align: center; color: var(--muted); }
    dialog { width: min(640px, calc(100% - 24px)); border: 1px solid var(--line); border-radius: 7px; padding: 0; color: var(--ink); }
    dialog::backdrop { background: rgba(14,22,18,.42); }
    .dialog-body { padding: 18px; }
    dialog h2 { margin: 0 0 13px; font-size: 1.15rem; letter-spacing: 0; }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .wide { grid-column: 1 / -1; }
    .dialog-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 16px; }
    .summary-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
    .summary-item { padding: 10px; border: 1px solid var(--line); border-radius: 5px; }
    .summary-item strong { display: block; font-size: 1.25rem; }
    .summary-item span { color: var(--muted); font-size: .76rem; }
    .toast { position: fixed; right: 16px; bottom: 16px; z-index: 20; max-width: min(420px, calc(100% - 32px)); padding: 9px 12px; border-radius: 5px; background: #1f2924; color: #fff; font-size: .83rem; }
    @media (max-width: 820px) {
      .shell { width: min(100% - 20px, 1440px); }
      .filters { grid-template-columns: 1fr 1fr; }
      .progress { width: 100%; margin-left: 0; }
      .summary-grid { grid-template-columns: 1fr 1fr; }
    }
    @media (max-width: 520px) {
      header .shell { padding-top: 15px; }
      h1 { font-size: 1.35rem; }
      .filters, .form-grid { grid-template-columns: 1fr; }
      .wide { grid-column: auto; }
      .toolbar-actions > button, .toolbar-actions > .file-button { flex: 1 1 auto; justify-content: center; }
    }
  </style>
</head>
<body>
  <header>
    <div class="shell">
      <h1>__PAGE_TITLE__</h1>
      <p class="lede">管理检索时使用的期刊优先范围。期刊范围不是证据强度；“优先关注”只影响排序。“移出范围”在仅排序模式下不保证该刊论文不会出现。</p>
    </div>
  </header>
  <section class="first-use" aria-label="首次使用建议">
    <div class="shell">
      <strong>锂电研究默认重点期刊范围包含 51 本相关期刊</strong>
      <span class="subtle">这是通用、静态的起点，建议在用于项目检索前审阅。</span>
      <div class="choice-row" aria-label="首次使用选项">
        <button type="button" data-first-use="topic">按研究主题快速审阅</button>
        <button type="button" data-first-use="all">查看完整列表</button>
        <button type="button" data-first-use="ranking">暂时仅用于排序</button>
        <button type="button" data-first-use="import">导入已有列表</button>
      </div>
    </div>
  </section>
  <section class="toolbar" aria-label="期刊审阅工具栏">
    <div class="shell">
      <div class="filters">
        <label>搜索<input id="text-filter" type="text" placeholder="期刊名或 ISSN"></label>
        <label>主题<select id="topic-filter"><option value="">全部主题</option></select></label>
        <label>来源<select id="origin-filter"><option value="">全部来源</option></select></label>
        <label>状态<select id="status-filter"><option value="">全部状态</option></select></label>
      </div>
      <div class="toolbar-actions">
        <button type="button" id="select-visible">选择当前结果</button>
        <label>批量操作<select id="bulk-decision"><option value="">选择操作</option><option value="keep">保留</option><option value="prefer">优先关注</option><option value="remove">移出范围</option><option value="pending">待定</option></select></label>
        <button type="button" id="apply-bulk">应用到所选</button>
        <button type="button" id="undo" disabled>撤销</button>
        <button type="button" id="add-journal">添加期刊</button>
        <label class="file-button">导入 CSV<input id="import-csv" type="file" accept=".csv,text/csv"></label>
        <button type="button" id="export-progress">导出进度</button>
        <label class="file-button">恢复进度<input id="restore-progress" type="file" accept=".csv,text/csv"></label>
        <button type="button" class="primary" id="preview">预览摘要</button>
        <span class="progress" id="progress" aria-live="polite"></span>
      </div>
    </div>
  </section>
  <main class="shell">
    <p class="notice">导入或新增期刊后仍需研究者判断。导出的决定仅记录期刊、ISSN、操作、优先级和理由，不包含身份、路径或内部标识。</p>
    <div class="table-wrap" tabindex="0" aria-label="可横向滚动的期刊审阅表">
      <table>
        <thead><tr><th class="select-col">选择</th><th class="journal-col">期刊</th><th class="issn-col">ISSN</th><th class="priority-col">优先级</th><th class="topic-col">主题</th><th class="origin-col">来源</th><th class="status-col">状态</th><th class="decision-col">决定</th></tr></thead>
        <tbody id="journal-rows"></tbody>
      </table>
      <p id="empty" class="empty" hidden>没有符合当前筛选条件的期刊。</p>
    </div>
  </main>

  <dialog id="add-dialog">
    <form id="add-form" class="dialog-body">
      <h2>添加期刊</h2>
      <div class="form-grid">
        <label>期刊名<input name="journal" type="text"></label>
        <label>ISSN<input name="issn" type="text" placeholder="0000-0000"></label>
        <label>初始关注方式<select name="priority"><option value="default">普通关注</option><option value="preferred">优先关注</option></select></label>
        <label class="wide">主题标签<input name="topic_tags" type="text" placeholder="用分号分隔"></label>
      </div>
      <div class="dialog-actions"><button type="button" data-close="add-dialog">取消</button><button type="submit" class="primary">添加</button></div>
    </form>
  </dialog>
  <dialog id="preview-dialog">
    <div class="dialog-body">
      <h2>期刊范围摘要</h2>
      <div id="preview-summary" class="summary-grid"></div>
      <p class="notice">“优先关注”只改变排序；范围决定不能替代对单篇论文证据强度的判断。</p>
      <div class="dialog-actions"><button type="button" data-close="preview-dialog">关闭</button></div>
    </div>
  </dialog>
  <div id="toast" class="toast" role="status" hidden></div>
  <script type="application/json" id="journal-data">__JOURNAL_DATA__</script>
  <script>
  'use strict';
  const contractFields = ['journal', 'issn', 'priority', 'active', 'topic_tags', 'origin', 'decision'];
  const decisionFields = ['journal', 'issn', 'decision', 'priority', 'reason'];
  const decisions = ['keep', 'prefer', 'remove', 'pending'];
  const labels = {keep: '保留', prefer: '优先关注', remove: '移出范围', pending: '待定'};
  const priorityLabels = {default: '普通关注', preferred: '优先关注'};
  const topicGroups = [
    {value: 'materials', label: '材料', terms: ['material', 'nano', 'carbon', 'polymer', 'metal', '材料']},
    {value: 'electrochemistry', label: '电化学', terms: ['electrochem', 'electrolyte', 'interface', 'separator', 'aging', '电化学']},
    {value: 'thermal-management', label: '热管理', terms: ['thermal', 'heat-transfer', 'thermal-management', '热管理']},
    {value: 'bms', label: 'BMS 与控制', terms: ['bms', 'control', 'state-estimation', 'diagnostic', 'prognostic', 'power-electronic', 'energy-management', 'ai-for-battery', '电池管理']},
    {value: 'vehicle-engineering', label: '车辆工程', terms: ['vehicle', 'transportation', 'charging', '车辆']},
    {value: 'general', label: '综合与前沿', terms: ['frontier', 'multidisciplinary', 'fundamental-chemistry', 'energy-letters', 'emerging-energy', '综合']},
  ];
  const payload = JSON.parse(document.getElementById('journal-data').textContent);
  let rows = payload.rows.map(row => ({...row, reason: ''}));
  let visibleRows = rows.slice();
  const selected = new Set();
  const history = [];
  const body = document.getElementById('journal-rows');
  const empty = document.getElementById('empty');
  const progress = document.getElementById('progress');
  const filters = {
    text: document.getElementById('text-filter'), topic: document.getElementById('topic-filter'),
    origin: document.getElementById('origin-filter'), status: document.getElementById('status-filter')
  };

  function splitTags(value) {
    return String(value || '').split(';').map(item => item.trim()).filter(Boolean);
  }

  function topicGroupValues(value) {
    const normalized = splitTags(value).join(' ').toLocaleLowerCase();
    const matched = topicGroups
      .filter(group => group.terms.some(term => normalized.includes(term)))
      .map(group => group.value);
    return matched.length ? matched : ['general'];
  }

  function topicGroupLabels(value) {
    const values = new Set(topicGroupValues(value));
    return topicGroups.filter(group => values.has(group.value)).map(group => group.label);
  }

  function originLabel(value) {
    const normalized = String(value || '').toLocaleLowerCase();
    if (normalized.startsWith('bundled') || normalized === 'default') return '内置默认范围';
    if (normalized === 'project') return '项目新增';
    if (normalized.includes('import')) return '导入名单';
    return normalized ? '用户提供' : '未标注';
  }

  function priorityLabel(value) {
    return priorityLabels[String(value || '').toLocaleLowerCase()] || '普通关注';
  }

  function identity(row) {
    return `${String(row.journal).trim().toLocaleLowerCase()}\u001f${String(row.issn).trim().toLocaleLowerCase()}`;
  }

  function snapshot() {
    history.push(rows.map(row => ({...row})));
    document.getElementById('undo').disabled = false;
  }

  function showToast(message) {
    const toast = document.getElementById('toast');
    toast.textContent = message;
    toast.hidden = false;
    window.setTimeout(() => { toast.hidden = true; }, 2600);
  }

  function option(select, value, label = value) {
    const node = document.createElement('option');
    node.value = value;
    node.textContent = label;
    select.appendChild(node);
  }

  function refreshFilterOptions() {
    const selectedTopic = filters.topic.value;
    const selectedOrigin = filters.origin.value;
    filters.topic.replaceChildren(new Option('全部主题', ''));
    filters.origin.replaceChildren(new Option('全部来源', ''));
    const availableTopics = new Set(rows.flatMap(row => topicGroupValues(row.topic_tags)));
    topicGroups.filter(group => availableTopics.has(group.value)).forEach(group => option(filters.topic, group.value, group.label));
    [...new Set(rows.map(row => row.origin).filter(Boolean))]
      .sort()
      .forEach(value => option(filters.origin, value, originLabel(value)));
    filters.topic.value = selectedTopic;
    filters.origin.value = selectedOrigin;
  }

  function appendText(parent, tag, value, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = value;
    parent.appendChild(node);
    return node;
  }

  function setDecision(row, decision) {
    if (row.decision === decision) return;
    snapshot();
    row.decision = decision;
    applyFilters();
  }

  function renderRow(row) {
    const tr = document.createElement('tr');
    const key = identity(row);
    const selectionCell = document.createElement('td');
    selectionCell.className = 'select-col';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = selected.has(key);
    checkbox.setAttribute('aria-label', `选择 ${row.journal}`);
    checkbox.addEventListener('change', () => {
      if (checkbox.checked) selected.add(key); else selected.delete(key);
      updateProgress();
    });
    selectionCell.appendChild(checkbox);
    tr.appendChild(selectionCell);
    appendText(tr, 'td', row.journal, 'journal-name');
    appendText(tr, 'td', row.issn || '—');
    appendText(tr, 'td', priorityLabel(row.priority));
    appendText(tr, 'td', topicGroupLabels(row.topic_tags).join(' · '));
    appendText(tr, 'td', originLabel(row.origin));
    appendText(tr, 'td', row.active === 'true' ? '启用' : '停用');
    const decisionCell = document.createElement('td');
    const segments = document.createElement('div');
    segments.className = 'segments';
    segments.setAttribute('role', 'group');
    segments.setAttribute('aria-label', `${row.journal} 的范围决定`);
    decisions.forEach(value => {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.decision = value;
      button.textContent = labels[value];
      button.setAttribute('aria-pressed', String(row.decision === value));
      button.addEventListener('click', () => setDecision(row, value));
      segments.appendChild(button);
    });
    decisionCell.appendChild(segments);
    const reason = document.createElement('input');
    reason.type = 'text';
    reason.className = 'reason-input';
    reason.placeholder = '理由（可选）';
    reason.value = row.reason || '';
    reason.setAttribute('aria-label', `${row.journal} 的决定理由`);
    reason.addEventListener('change', () => {
      const value = reason.value.trim();
      if (value === row.reason) return;
      snapshot();
      row.reason = value;
      updateProgress();
    });
    decisionCell.appendChild(reason);
    tr.appendChild(decisionCell);
    return tr;
  }

  function updateProgress() {
    const reviewed = rows.filter(row => row.decision !== 'pending').length;
    progress.textContent = `显示 ${visibleRows.length} / ${rows.length} · 已处理 ${reviewed} · 待定 ${rows.length - reviewed} · 已选 ${selected.size}`;
  }

  function applyFilters() {
    const needle = filters.text.value.trim().toLocaleLowerCase();
    visibleRows = rows.filter(row =>
      (!needle || `${row.journal} ${row.issn}`.toLocaleLowerCase().includes(needle)) &&
      (!filters.topic.value || topicGroupValues(row.topic_tags).includes(filters.topic.value)) &&
      (!filters.origin.value || row.origin === filters.origin.value) &&
      (!filters.status.value || row.decision === filters.status.value)
    );
    body.replaceChildren(...visibleRows.map(renderRow));
    empty.hidden = visibleRows.length !== 0;
    updateProgress();
  }

  function parseCsv(text) {
    const records = [];
    let record = [], field = '', quoted = false;
    for (let index = 0; index < text.length; index += 1) {
      const char = text[index];
      if (quoted && char === '"' && text[index + 1] === '"') { field += '"'; index += 1; }
      else if (char === '"') quoted = !quoted;
      else if (!quoted && char === ',') { record.push(field); field = ''; }
      else if (!quoted && (char === '\n' || char === '\r')) {
        if (char === '\r' && text[index + 1] === '\n') index += 1;
        record.push(field); field = '';
        if (record.some(value => value !== '')) records.push(record);
        record = [];
      } else field += char;
    }
    if (field || record.length) { record.push(field); records.push(record); }
    return records;
  }

  function csvRows(text, requiredFields) {
    const records = parseCsv(text.replace(/^\uFEFF/, ''));
    if (!records.length || records[0].join(',') !== requiredFields.join(',')) {
      throw new Error(`CSV 表头必须为 ${requiredFields.join(',')}`);
    }
    return records.slice(1).map(values => Object.fromEntries(requiredFields.map((field, index) => [field, String(values[index] || '').trim()])));
  }

  function validImportedRow(row) {
    return row.journal && ['true', 'false'].includes(row.active) && decisions.includes(row.decision);
  }

  async function importCsv(file) {
    const imported = csvRows(await file.text(), contractFields);
    if (!imported.every(validImportedRow)) throw new Error('导入行缺少期刊名，或 active / decision 值无效。');
    const existing = new Set(rows.map(identity));
    const additions = imported.filter(row => !existing.has(identity(row)));
    if (!additions.length) { showToast('没有可添加的新期刊。'); return; }
    snapshot();
    rows.push(...additions.map(row => ({...row, reason: ''})));
    refreshFilterOptions();
    applyFilters();
    showToast(`已导入 ${additions.length} 本期刊。`);
  }

  function spreadsheetSafe(value) {
    const text = String(value || '').replace(/[\r\n]+/g, ' ').trim();
    return /^[=+\-@]/.test(text) ? `'${text}` : text;
  }

  function csvCell(value) {
    return `"${spreadsheetSafe(value).replaceAll('"', '""')}"`;
  }

  function exportDecisions() {
    const lines = [decisionFields.map(csvCell).join(',')];
    rows.forEach(row => lines.push(decisionFields.map(field => csvCell(row[field])).join(',')));
    return lines.join('\r\n') + '\r\n';
  }

  function downloadText(value) {
    const url = URL.createObjectURL(new Blob([value], {type: 'text/csv;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'journal-review-progress.csv';
    link.click();
    URL.revokeObjectURL(url);
  }

  async function restoreProgress(file) {
    const restored = csvRows(await file.text(), decisionFields);
    if (!restored.every(row => row.journal && decisions.includes(row.decision))) throw new Error('进度文件包含无效决定。');
    const byIdentity = new Map(restored.map(row => [identity(row), row]));
    const affected = rows.filter(row => byIdentity.has(identity(row))).length;
    if (!affected) { showToast('进度文件没有匹配当前列表。'); return; }
    snapshot();
    rows.forEach(row => {
      const saved = byIdentity.get(identity(row));
      if (saved) { row.decision = saved.decision; row.priority = saved.priority; row.reason = saved.reason; }
    });
    applyFilters();
    showToast(`已恢复 ${affected} 本期刊的进度。`);
  }

  function openPreview() {
    const summary = document.getElementById('preview-summary');
    summary.replaceChildren();
    decisions.forEach(value => {
      const item = document.createElement('div');
      item.className = 'summary-item';
      appendText(item, 'strong', String(rows.filter(row => row.decision === value).length));
      appendText(item, 'span', labels[value]);
      summary.appendChild(item);
    });
    document.getElementById('preview-dialog').showModal();
  }

  filters.status.replaceChildren(new Option('全部状态', ''));
  decisions.forEach(value => {
    const node = new Option(labels[value], value);
    filters.status.appendChild(node);
  });
  Object.values(filters).forEach(control => control.addEventListener(control === filters.text ? 'input' : 'change', applyFilters));
  document.getElementById('select-visible').addEventListener('click', () => {
    visibleRows.forEach(row => selected.add(identity(row)));
    applyFilters();
  });
  document.getElementById('apply-bulk').addEventListener('click', () => {
    const decision = document.getElementById('bulk-decision').value;
    const affected = rows.filter(row => selected.has(identity(row)) && row.decision !== decision);
    if (!decision || !affected.length) { showToast('请选择操作和需要更新的期刊。'); return; }
    if (!window.confirm(`确认将 ${affected.length} 本期刊设为“${labels[decision]}”？`)) return;
    snapshot();
    affected.forEach(row => { row.decision = decision; });
    selected.clear();
    applyFilters();
  });
  document.getElementById('undo').addEventListener('click', () => {
    if (!history.length) return;
    rows = history.pop();
    document.getElementById('undo').disabled = history.length === 0;
    selected.clear(); refreshFilterOptions(); applyFilters(); showToast('已撤销上一步。');
  });
  document.getElementById('add-journal').addEventListener('click', () => document.getElementById('add-dialog').showModal());
  document.getElementById('add-form').addEventListener('submit', event => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget));
    const row = {journal: String(values.journal).trim(), issn: String(values.issn).trim(), priority: String(values.priority).trim(), active: 'true', topic_tags: String(values.topic_tags).trim(), origin: 'project', decision: 'pending', reason: ''};
    if (!row.journal && !row.issn) { showToast('请至少填写期刊名或 ISSN。'); return; }
    if (rows.some(existing => identity(existing) === identity(row))) { showToast('该期刊已在列表中。'); return; }
    snapshot(); rows.push(row); event.currentTarget.reset(); document.getElementById('add-dialog').close(); refreshFilterOptions(); applyFilters();
  });
  document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => document.getElementById(button.dataset.close).close()));
  document.getElementById('import-csv').addEventListener('change', event => { if (event.target.files[0]) importCsv(event.target.files[0]).catch(error => showToast(error.message)); event.target.value = ''; });
  document.getElementById('restore-progress').addEventListener('change', event => { if (event.target.files[0]) restoreProgress(event.target.files[0]).catch(error => showToast(error.message)); event.target.value = ''; });
  document.getElementById('export-progress').addEventListener('click', () => downloadText(exportDecisions()));
  document.getElementById('preview').addEventListener('click', openPreview);
  document.querySelectorAll('[data-first-use]').forEach(button => button.addEventListener('click', () => {
    const choice = button.dataset.firstUse;
    if (choice === 'import') document.getElementById('import-csv').click();
    if (choice === 'all') { Object.values(filters).forEach(control => { control.value = ''; }); applyFilters(); }
    if (choice === 'topic') filters.topic.focus();
    if (choice === 'ranking') showToast('当前范围可暂时仅用于排序；移出范围不保证论文不会出现。');
  }));

  refreshFilterOptions();
  applyFilters();
  </script>
</body>
</html>
'''


if __name__ == "__main__":
    raise SystemExit(main())
