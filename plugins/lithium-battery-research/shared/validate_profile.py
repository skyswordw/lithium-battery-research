#!/usr/bin/env python3
"""Validate the shared journal profile and optionally refresh CAS warning checks."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PROFILE = BASE_DIR / "journal-pool.csv"
DEFAULT_SCHEMA = BASE_DIR / "journal-pool.schema.json"
DEFAULT_WARNING_PROFILE = BASE_DIR / "warning-journals.csv"
DEFAULT_WARNING_POLICY = BASE_DIR / "warning-list-policy.json"


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", value)


def normalize_issn(value: str) -> str:
    return value.strip().upper()


def is_valid_issn(value: str) -> bool:
    value = normalize_issn(value)
    if not re.fullmatch(r"[0-9]{4}-[0-9]{3}[0-9X]", value):
        return False
    compact = value.replace("-", "")
    weighted_sum = sum((8 - index) * int(char) for index, char in enumerate(compact[:7]))
    check_value = (11 - weighted_sum % 11) % 11
    expected = "X" if check_value == 10 else str(check_value)
    return compact[-1] == expected


def load_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def load_profile(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def validate_rows(
    header: list[str], rows: list[dict[str, str]], schema: dict, warning_policy: dict
) -> list[str]:
    errors: list[str] = []
    required = schema["required"]
    if header != required:
        errors.append(f"CSV header must be exactly {required}; found {header}")

    properties = schema["properties"]
    title_owners: dict[str, int] = {}
    issn_owners: dict[str, tuple[int, str]] = {}
    tier_counts: Counter[str] = Counter()
    active_total = 0
    required_warning_status = warning_policy["active_required_status"]
    tier_ranking = schema["x-tier-ranking"]

    for line_number, row in enumerate(rows, start=2):
        for field in required:
            value = row.get(field, "")
            if not value:
                errors.append(f"line {line_number}: {field} is required")
                continue
            allowed = properties[field].get("enum")
            if allowed and value not in allowed:
                errors.append(f"line {line_number}: invalid {field}={value!r}")
            pattern = properties[field].get("pattern")
            if pattern and not re.fullmatch(pattern, value):
                errors.append(f"line {line_number}: malformed {field}={value!r}")

        title_key = normalize_title(row.get("journal", ""))
        if title_key:
            previous = title_owners.get(title_key)
            if previous is not None:
                errors.append(f"line {line_number}: duplicate journal title (first at line {previous})")
            else:
                title_owners[title_key] = line_number

        value = normalize_issn(row.get("issn", ""))
        if value and not is_valid_issn(value):
            errors.append(f"line {line_number}: invalid ISSN checksum for issn={value!r}")
        if value:
            owner = issn_owners.get(value)
            if owner and owner[0] != line_number:
                errors.append(f"line {line_number}: issn={value!r} already belongs to line {owner[0]}")
            else:
                issn_owners[value] = (line_number, "issn")

        tier = row.get("journal_tier", "")
        ranking = row.get("cas_zone_candidate", "")
        expected_ranking = tier_ranking.get(tier)
        if expected_ranking and ranking != expected_ranking:
            errors.append(
                f"line {line_number}: tier {tier!r} requires {expected_ranking!r}, found {ranking!r}"
            )

        if row.get("active") == "true":
            active_total += 1
            tier_counts[tier] += 1
            if row.get("warning_status") != required_warning_status:
                errors.append(
                    f"line {line_number}: active journal must have warning_status={required_warning_status!r}"
                )

    expected_counts = schema["x-profile-counts"]
    if active_total != expected_counts["active_total"]:
        errors.append(
            f"active journal count must be {expected_counts['active_total']}; found {active_total}"
        )
    for tier in tier_ranking:
        expected = expected_counts[tier]
        actual = tier_counts[tier]
        if actual != expected:
            errors.append(f"active {tier} count must be {expected}; found {actual}")
    return errors


def validate_warning_rows(header: list[str], rows: list[dict[str, str]]) -> list[str]:
    required = ["journal", "warning_year", "warning_level"]
    errors: list[str] = []
    if header != required:
        errors.append(f"warning CSV header must be exactly {required}; found {header}")
    seen: set[tuple[str, str]] = set()
    for line_number, row in enumerate(rows, start=2):
        for field in required:
            if not row.get(field, "").strip():
                errors.append(f"warning line {line_number}: {field} is required")
        year = row.get("warning_year", "")
        if year and not re.fullmatch(r"20[0-9]{2}", year):
            errors.append(f"warning line {line_number}: invalid warning_year={year!r}")
        key = (normalize_title(row.get("journal", "")), year)
        if key in seen:
            errors.append(f"warning line {line_number}: duplicate journal/year warning record")
        seen.add(key)
    return errors


def warning_profile_records(rows: Iterable[dict[str, str]]) -> list[dict[str, object]]:
    return [
        {
            "year": int(row["warning_year"]),
            "journal": row["journal"],
            "issns": set(),
        }
        for row in rows
        if row.get("journal") and row.get("warning_year", "").isdigit()
    ]


class TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, list[str]]] = []
        self._row_kind = ""
        self._cells: list[str] = []
        self._cell_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._row_kind = ""
            self._cells = []
        elif tag in {"th", "td"}:
            self._row_kind = "header" if tag == "th" else self._row_kind or "data"
            self._cell_parts = []

    def handle_data(self, data: str) -> None:
        if self._cell_parts is not None:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self._cell_parts is not None:
            value = " ".join("".join(self._cell_parts).split())
            self._cells.append(value)
            self._cell_parts = None
        elif tag == "tr" and self._cells:
            self.rows.append((self._row_kind or "data", self._cells))


def parse_warning_page(content: str, year: int) -> list[dict[str, object]]:
    parser = TableParser()
    parser.feed(content)
    headers: list[str] = []
    records: list[dict[str, object]] = []
    for kind, cells in parser.rows:
        if kind == "header":
            headers = cells
            continue
        if not headers:
            continue
        journal_index = next(
            (index for index, value in enumerate(headers) if value in {"期刊", "刊名"}), None
        )
        if journal_index is None:
            continue
        missing_leading_cells = max(0, len(headers) - len(cells))
        adjusted_journal_index = max(0, journal_index - missing_leading_cells)
        if adjusted_journal_index >= len(cells):
            continue
        journal = cells[adjusted_journal_index].strip()
        if not journal:
            continue
        issns: set[str] = set()
        issn_index = next(
            (index for index, value in enumerate(headers) if "ISSN" in value.upper()), None
        )
        if issn_index is not None:
            adjusted_issn_index = max(0, issn_index - missing_leading_cells)
            if adjusted_issn_index < len(cells):
                issns.update(
                    normalize_issn(match)
                    for match in re.findall(r"[0-9]{4}-[0-9]{3}[0-9Xx]", cells[adjusted_issn_index])
                )
        records.append({"year": year, "journal": journal, "issns": issns})
    return records


def fetch_warning_records(policy: dict, timeout: float = 20.0) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for edition in policy["official_editions"]:
        request = urllib.request.Request(
            edition["url"],
            headers={"Accept": "text/markdown,text/plain;q=0.9,*/*;q=0.1"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = response.read().decode("utf-8")
        parsed = parse_warning_page(content, int(edition["year"]))
        if not parsed:
            raise ValueError(f"official warning-list edition {edition['year']} had no parseable rows")
        records.extend(parsed)
    return records


def find_warning_hits(
    rows: Iterable[dict[str, str]], warning_records: Iterable[dict[str, object]]
) -> list[tuple[str, int]]:
    warning_titles: dict[str, int] = {}
    warning_issns: dict[str, int] = {}
    for record in warning_records:
        year = int(record["year"])
        warning_titles[normalize_title(str(record["journal"]))] = year
        for issn in record.get("issns", set()):
            warning_issns[normalize_issn(str(issn))] = year

    hits: set[tuple[str, int]] = set()
    for row in rows:
        if row.get("active") != "true":
            continue
        title_year = warning_titles.get(normalize_title(row["journal"]))
        if title_year:
            hits.add((row["journal"], title_year))
        issn_year = warning_issns.get(normalize_issn(row.get("issn", "")))
        if issn_year:
            hits.add((row["journal"], issn_year))
    return sorted(hits)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--warning-profile", type=Path, default=DEFAULT_WARNING_PROFILE)
    parser.add_argument("--warning-policy", type=Path, default=DEFAULT_WARNING_POLICY)
    parser.add_argument("--check-official-warning-lists", action="store_true")
    parser.add_argument("--timeout", type=float, default=20.0)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    schema = load_json(args.schema)
    policy = load_json(args.warning_policy)
    header, rows = load_profile(args.profile)
    warning_header, warning_rows = load_profile(args.warning_profile)
    errors = validate_rows(header, rows, schema, policy)
    errors.extend(validate_warning_rows(warning_header, warning_rows))
    for journal, year in find_warning_hits(rows, warning_profile_records(warning_rows)):
        errors.append(f"active journal is on the bundled {year} warning list: {journal}")

    if args.check_official_warning_lists:
        try:
            warning_records = fetch_warning_records(policy, timeout=args.timeout)
        except Exception as exc:  # Network and format failures must fail closed.
            errors.append(f"official warning-list refresh failed: {exc}")
        else:
            for journal, year in find_warning_hits(rows, warning_records):
                errors.append(f"active journal is on the official {year} warning list: {journal}")

    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    mode = "live-official-warning-check" if args.check_official_warning_lists else "offline-profile"
    print(f"OK: {len(rows)} journals validated ({mode})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
