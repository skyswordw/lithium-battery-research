#!/usr/bin/env python3
"""Run the bundled Nature Downloader for Finder include records."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence


MAPPING_FIELDS = ("record_id", "doi", "file_path", "status")
FAILED_STATUS = "failed_after_retry"
DEFAULT_BATCH_SIZE = 5
PROCESS_STARTUP_BUDGET_SECONDS = 30
PER_RECORD_BUDGET_SECONDS = 150
MANUAL_HANDOFF_STATUSES = frozenset({
    "available_not_downloaded",
    "carsi_waiting_user",
    "publisher_verification_waiting_user",
    "sciencedirect_robot_check",
    "publisher_blocked_waiting_user",
})
Runner = Callable[..., subprocess.CompletedProcess[str]]


class AdapterError(RuntimeError):
    """Expected Finder input or adapter invocation error."""


def clean(value: object) -> str:
    return " ".join(str(value or "").split())


def normalize_doi(value: object) -> str:
    text = clean(value).lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
    return text.rstrip(".,;)")


def read_finder_includes(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise AdapterError(f"Finder ledger not found: {path}")
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fields = set(reader.fieldnames or [])
        required = {"record_id", "doi", "title", "decision"}
        missing = sorted(required - fields)
        if missing:
            raise AdapterError("Finder ledger is missing fields: " + ", ".join(missing))
        rows = []
        seen: set[str] = set()
        for line, source in enumerate(reader, start=2):
            decision = clean(source.get("decision")).casefold()
            if decision not in {"include", "included"}:
                continue
            record_id = clean(source.get("record_id"))
            title = clean(source.get("title"))
            if not record_id or record_id in seen:
                raise AdapterError(f"Finder row {line} has a missing or duplicate record_id")
            if not title:
                raise AdapterError(f"Finder row {line} has no title")
            seen.add(record_id)
            rows.append({"record_id": record_id, "doi": normalize_doi(source.get("doi")), "title": title})
    return rows


def write_mapping(path: Path, rows: Iterable[Mapping[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MAPPING_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def invocation_timeout(record_count: int, configured_seconds: int | None = None) -> int:
    if configured_seconds is not None:
        return configured_seconds
    return PROCESS_STARTUP_BUDGET_SECONDS + PER_RECORD_BUDGET_SECONDS * max(1, record_count)


def invoke(
    command: Sequence[str],
    runner: Runner = subprocess.run,
    *,
    timeout_seconds: int,
) -> dict[str, object] | None:
    try:
        result = runner(
            list(command),
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout)
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def relative_file(value: object, output_dir: Path) -> str:
    raw = clean(value)
    if not raw:
        return ""
    path = Path(raw).expanduser()
    try:
        return path.resolve().relative_to(output_dir.resolve()).as_posix()
    except ValueError:
        return str(path)


def result_rows(payload: dict[str, object] | None) -> list[dict[str, object]]:
    values = payload.get("results", []) if payload else []
    return [item for item in values if isinstance(item, dict)] if isinstance(values, list) else []


def manual_handoff_record_ids(rows: Iterable[Mapping[str, str]]) -> list[str]:
    return [
        clean(row.get("record_id"))
        for row in rows
        if clean(row.get("status")) in MANUAL_HANDOFF_STATUSES
    ]


def run_downloads(
    records: list[dict[str, str]],
    *,
    output_dir: Path,
    node: str,
    downloader_script: Path,
    proxy: str,
    open_access: bool,
    include_si: bool,
    batch_size: int,
    experimental_cdp: bool = False,
    batch_timeout_seconds: int | None = None,
    runner: Runner = subprocess.run,
) -> list[dict[str, str]]:
    mapping = {
        item["record_id"]: {
            "record_id": item["record_id"],
            "doi": item["doi"],
            "file_path": "",
            "status": FAILED_STATUS,
        }
        for item in records
    }
    doi_records = [item for item in records if item["doi"]]
    for start in range(0, len(doi_records), batch_size):
        group = doi_records[start:start + batch_size]
        command = [
            node,
            str(downloader_script),
            "--dois",
            ",".join(item["doi"] for item in group),
            "--count",
            str(len(group)),
            "--out",
            str(output_dir),
            "--proxy",
            proxy,
        ]
        if include_si:
            command.append("--si")
        if experimental_cdp:
            command.append("--experimental-cdp")
        payload = invoke(
            command,
            runner,
            timeout_seconds=invocation_timeout(len(group), batch_timeout_seconds),
        )
        by_doi = {
            normalize_doi(item.get("doi")): item
            for item in result_rows(payload)
            if normalize_doi(item.get("doi"))
        }
        for source in group:
            result = by_doi.get(source["doi"], {})
            mapping[source["record_id"]].update(
                file_path=relative_file(result.get("file"), output_dir),
                status=clean(result.get("status")) or FAILED_STATUS,
            )

    for source in (item for item in records if not item["doi"]):
        command = [node, str(downloader_script)]
        if open_access:
            command.extend(["--title", source["title"], "--open-access"])
        else:
            command.extend(["--topic", source["title"], "--title", source["title"], "--count", "1"])
        command.extend(["--out", str(output_dir), "--proxy", proxy])
        if include_si:
            command.append("--si")
        if experimental_cdp:
            command.append("--experimental-cdp")
        results = result_rows(
            invoke(
                command,
                runner,
                timeout_seconds=invocation_timeout(1, batch_timeout_seconds),
            )
        )
        result = results[0] if results else {}
        mapping[source["record_id"]].update(
            file_path=relative_file(result.get("file"), output_dir),
            status=clean(result.get("status")) or FAILED_STATUS,
        )
    return [mapping[item["record_id"]] for item in records]


def build_parser() -> argparse.ArgumentParser:
    root = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--finder-dir", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mapping", type=Path)
    parser.add_argument("--node", default="node")
    parser.add_argument("--downloader-script", type=Path, default=root / "batch_download.mjs")
    parser.add_argument("--proxy", default="http://127.0.0.1:3456")
    parser.add_argument("--open-access", action="store_true")
    parser.add_argument("--si", action="store_true")
    parser.add_argument(
        "--experimental-cdp",
        action="store_true",
        help="explicitly enable the unverified external CDP backend after manual compatibility review",
    )
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--batch-timeout-seconds",
        type=int,
        help=(
            "maximum wall time for each Node invocation; default is derived as "
            "30 seconds plus 150 seconds per record"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if bool(args.finder_dir) == bool(args.ledger):
        print("error: provide exactly one of --finder-dir or --ledger", file=sys.stderr)
        return 2
    if not 1 <= args.batch_size <= 20:
        print("error: --batch-size must be between 1 and 20", file=sys.stderr)
        return 2
    if args.batch_timeout_seconds is not None and args.batch_timeout_seconds < 30:
        print("error: --batch-timeout-seconds must be at least 30", file=sys.stderr)
        return 2
    if not args.experimental_cdp:
        print(
            "error: external CDP backend is experimental; review it manually and pass --experimental-cdp",
            file=sys.stderr,
        )
        return 2
    ledger = args.ledger or args.finder_dir / "02-paper-ledger.csv"
    output_dir = args.out.expanduser().resolve()
    mapping_path = (args.mapping or output_dir / "download-mapping.csv").expanduser().resolve()
    try:
        records = read_finder_includes(ledger)
        output_dir.mkdir(parents=True, exist_ok=True)
        rows = run_downloads(
            records,
            output_dir=output_dir,
            node=args.node,
            downloader_script=args.downloader_script,
            proxy=args.proxy,
            open_access=args.open_access,
            include_si=args.si,
            batch_size=args.batch_size,
            experimental_cdp=args.experimental_cdp,
            batch_timeout_seconds=args.batch_timeout_seconds,
        )
        write_mapping(mapping_path, rows)
    except AdapterError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    downloaded = sum(bool(row["file_path"]) for row in rows)
    print(f"Finder records={len(rows)} files={downloaded} mapping={mapping_path}")
    handoff_ids = manual_handoff_record_ids(rows)
    if handoff_ids:
        print(
            "Manual PDF download required for: "
            + ", ".join(handoff_ids)
            + ". Use the open Chrome tab, then attach each PDF in chat or pass its local path to Reader --pdf."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
