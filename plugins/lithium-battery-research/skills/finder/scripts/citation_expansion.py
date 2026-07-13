#!/usr/bin/env python3
"""Expand OpenAlex citation links and report cautious search-saturation hints.

This module retrieves metadata only.  It does not request or download full text,
and every network call is injectable for deterministic offline testing.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

try:
    from .source_runtime import CheckpointStore
except ImportError:  # Support direct execution and importlib-based tests.
    script_directory = str(Path(__file__).resolve().parent)
    if script_directory not in sys.path:
        sys.path.insert(0, script_directory)
    from source_runtime import CheckpointStore


HttpGet = Callable[[str, Mapping[str, str]], tuple[int, Mapping[str, str], bytes]]

OPENALEX_API = "https://api.openalex.org"
OPENALEX_ID_RE = re.compile(r"(?:https?://(?:api\.)?openalex\.org/(?:works/)?)?(W\d+)\Z", re.I)
DOI_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", re.I)
SELECT_FIELDS = (
    "id", "doi", "title", "publication_date", "type", "authorships",
    "primary_location", "cited_by_count", "referenced_works",
    "abstract_inverted_index", "keywords", "concepts",
)
SATURATION_DISCLAIMER = (
    "A saturation hint is a search-stopping aid, not proof that the literature "
    "search is complete or fully comprehensive."
)


def normalize_doi(value: Any) -> str:
    """Return a canonical bare DOI or an empty string."""
    text = urllib.parse.unquote(str(value or "").strip()).casefold()
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    match = DOI_RE.search(text)
    return match.group(0).rstrip(".,;)]}") if match else ""


def normalize_openalex_id(value: Any) -> str:
    """Return an upper-case OpenAlex work ID or an empty string."""
    match = OPENALEX_ID_RE.fullmatch(str(value or "").strip())
    return match.group(1).upper() if match else ""


def _query_url(path: str, parameters: Sequence[tuple[str, Any]]) -> str:
    query = urllib.parse.urlencode([(key, str(value)) for key, value in parameters])
    return f"{OPENALEX_API}{path}?{query}"


def build_seed_metadata_url(seed: str) -> str:
    """Build an OpenAlex metadata lookup for a DOI or OpenAlex work ID."""
    openalex_id = normalize_openalex_id(seed)
    if openalex_id:
        return _query_url(f"/works/{openalex_id}", (("select", ",".join(SELECT_FIELDS)),))
    doi = normalize_doi(seed)
    if doi:
        return _query_url(
            "/works",
            (("filter", f"doi:{doi}"), ("per-page", 1), ("select", ",".join(SELECT_FIELDS))),
        )
    raise ValueError(f"seed must be a DOI or OpenAlex work ID: {seed!r}")


def build_cited_by_url(
    openalex_id: str,
    *,
    cursor: str = "*",
    per_page: int = 100,
) -> str:
    """Build a cursor-paginated OpenAlex query for works citing one seed."""
    identifier = normalize_openalex_id(openalex_id)
    if not identifier:
        raise ValueError(f"invalid OpenAlex work ID: {openalex_id!r}")
    if not 1 <= per_page <= 200:
        raise ValueError("per_page must be between 1 and 200")
    return _query_url(
        "/works",
        (
            ("filter", f"cites:{identifier}"),
            ("cursor", cursor),
            ("per-page", per_page),
            ("select", ",".join(SELECT_FIELDS)),
        ),
    )


def build_references_url(openalex_ids: Iterable[str]) -> str:
    """Build one OpenAlex OR-filter query for referenced-work metadata."""
    identifiers = sorted({normalize_openalex_id(value) for value in openalex_ids})
    if not identifiers or "" in identifiers:
        raise ValueError("openalex_ids must contain valid OpenAlex work IDs")
    if len(identifiers) > 50:
        raise ValueError("one reference query may contain at most 50 OpenAlex IDs")
    return _query_url(
        "/works",
        (
            ("filter", f"openalex_id:{'|'.join(identifiers)}"),
            ("per-page", len(identifiers)),
            ("select", ",".join(SELECT_FIELDS)),
        ),
    )


def urllib_get(url: str, headers: Mapping[str, str]) -> tuple[int, Mapping[str, str], bytes]:
    request = urllib.request.Request(url, headers=dict(headers))
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, dict(response.headers.items()), response.read()


def _invoke_http(http_get: Any, url: str) -> tuple[int, Mapping[str, str], bytes]:
    getter = getattr(http_get, "get", http_get)
    return getter(url, {"Accept": "application/json"})


def _checkpoint_payload(
    *,
    url: str,
    operation: str,
    page: int,
    http_get: Any,
    checkpoint_store: CheckpointStore | None,
) -> tuple[Mapping[str, Any], bool]:
    parameters = {"operation": operation, "url": url}
    query = "OpenAlex citation expansion"
    payload: Any = None
    resumed = False
    if checkpoint_store is not None:
        payload = checkpoint_store.load_completed(
            query=query,
            source="OpenAlex",
            tier="T1",
            page=page,
            parameters=parameters,
        )
        resumed = payload is not None
    if payload is None:
        status, _, body = _invoke_http(http_get, url)
        if not 200 <= status < 300:
            raise RuntimeError(f"OpenAlex returned HTTP {status}")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("OpenAlex returned malformed JSON") from exc
        if checkpoint_store is not None:
            checkpoint_store.save_completed(
                query=query,
                source="OpenAlex",
                tier="T1",
                page=page,
                payload=payload,
                parameters=parameters,
            )
    if not isinstance(payload, Mapping):
        raise RuntimeError("OpenAlex response must be a JSON object")
    return payload, resumed


def _response_works(payload: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    if isinstance(payload.get("results"), list):
        return [item for item in payload["results"] if isinstance(item, Mapping)]
    if normalize_openalex_id(payload.get("id")):
        return [payload]
    raise RuntimeError("OpenAlex response does not contain work metadata")


def _abstract_text(value: Any) -> str:
    if isinstance(value, str):
        return " ".join(value.split())
    if not isinstance(value, Mapping):
        return ""
    positioned: list[tuple[int, str]] = []
    for word, positions in value.items():
        if not isinstance(positions, list):
            continue
        for position in positions:
            if isinstance(position, int):
                positioned.append((position, str(word)))
    return " ".join(word for _, word in sorted(positioned))


def _author_names(work: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    for authorship in work.get("authorships") or []:
        if not isinstance(authorship, Mapping):
            continue
        author = authorship.get("author")
        if isinstance(author, Mapping):
            name = " ".join(str(author.get("display_name") or "").split())
            if name:
                names.append(name)
    return names


def _source_metadata(work: Mapping[str, Any]) -> tuple[str, list[str]]:
    location = work.get("primary_location")
    source = location.get("source") if isinstance(location, Mapping) else None
    if not isinstance(source, Mapping):
        return "", []
    journal = " ".join(str(source.get("display_name") or "").split())
    raw_issns = source.get("issn") or []
    if isinstance(raw_issns, str):
        raw_issns = [raw_issns]
    issns = sorted({str(item).upper() for item in raw_issns if item})
    return journal, issns


def _named_values(values: Any) -> list[str]:
    names: list[str] = []
    for value in values or []:
        if isinstance(value, Mapping):
            name = value.get("display_name") or value.get("keyword")
        else:
            name = value
        text = " ".join(str(name or "").split())
        if text and text not in names:
            names.append(text)
    return names


def work_to_candidate(
    work: Mapping[str, Any],
    *,
    relation: str,
    seed_id: str,
    round_number: int,
) -> dict[str, Any]:
    """Project OpenAlex metadata into a Finder-friendly candidate mapping."""
    openalex_id = normalize_openalex_id(work.get("id"))
    if not openalex_id:
        raise ValueError("OpenAlex work is missing a valid id")
    authors = _author_names(work)
    journal, issns = _source_metadata(work)
    doi = normalize_doi(work.get("doi"))
    return {
        "openalex_id": openalex_id,
        "source_record_ids": f"https://openalex.org/{openalex_id}",
        "doi": doi,
        "title": " ".join(str(work.get("title") or "").split()),
        "authors": "; ".join(authors),
        "first_author": authors[0] if authors else "",
        "journal": journal,
        "journal_issn_eissn": "; ".join(issns),
        "publication_date": str(work.get("publication_date") or ""),
        "document_type": str(work.get("type") or ""),
        "abstract": _abstract_text(work.get("abstract_inverted_index")),
        "author_keywords": "; ".join(_named_values(work.get("keywords"))),
        "concepts": "; ".join(_named_values(work.get("concepts"))),
        "citation_count": str(work.get("cited_by_count") or 0),
        "metadata_source": "OpenAlex",
        "source_tier": "T1",
        "discovery_round": round_number,
        "discovery_relations": [relation],
        "discovered_from": [seed_id],
    }


def _record_keys(record: Mapping[str, Any]) -> set[str]:
    keys: set[str] = set()
    doi = normalize_doi(record.get("doi"))
    openalex_id = normalize_openalex_id(
        record.get("openalex_id") or record.get("id") or record.get("source_record_ids")
    )
    if doi:
        keys.add(f"doi:{doi}")
    if openalex_id:
        keys.add(f"openalex:{openalex_id}")
    title = " ".join(str(record.get("title") or "").casefold().split())
    author = " ".join(str(record.get("first_author") or "").casefold().split())
    if title:
        keys.add(f"title-author:{title}|{author}")
    return keys


def _failure(operation: str, seed_id: str, round_number: int, error: BaseException) -> dict[str, Any]:
    return {
        "source": "OpenAlex",
        "operation": operation,
        "seed_id": seed_id,
        "round": round_number,
        "error": f"{type(error).__name__}: {error}",
    }


def _normalise_directions(directions: Iterable[str]) -> tuple[str, ...]:
    aliases = {
        "reference": "reference",
        "references": "reference",
        "cited-by": "cited-by",
        "cited_by": "cited-by",
        "citing": "cited-by",
    }
    result: list[str] = []
    for raw in directions:
        key = str(raw).strip().casefold()
        if key == "both":
            values = ("reference", "cited-by")
        elif key in aliases:
            values = (aliases[key],)
        else:
            raise ValueError(f"unknown citation direction: {raw!r}")
        for value in values:
            if value not in result:
                result.append(value)
    if not result:
        raise ValueError("at least one citation direction is required")
    return tuple(result)


def _resolve_seed(
    seed: str,
    *,
    http_get: Any,
    checkpoint_store: CheckpointStore | None,
) -> tuple[Mapping[str, Any], bool]:
    url = build_seed_metadata_url(seed)
    payload, resumed = _checkpoint_payload(
        url=url,
        operation="resolve-seed",
        page=1,
        http_get=http_get,
        checkpoint_store=checkpoint_store,
    )
    works = _response_works(payload)
    if not works:
        raise RuntimeError(f"seed was not found in OpenAlex: {seed}")
    return works[0], resumed


def _reference_batches(work: Mapping[str, Any], size: int = 50) -> list[list[str]]:
    references = sorted(
        {
            normalize_openalex_id(value)
            for value in (work.get("referenced_works") or [])
            if normalize_openalex_id(value)
        }
    )
    return [references[index:index + size] for index in range(0, len(references), size)]


def _merge_discovery(candidate: dict[str, Any], relation: str, seed_id: str) -> None:
    candidate["discovery_relations"] = sorted(
        set(candidate.get("discovery_relations") or []) | {relation}
    )
    candidate["discovered_from"] = sorted(set(candidate.get("discovered_from") or []) | {seed_id})


def analyze_saturation(
    round_statistics: Sequence[Mapping[str, Any]],
    *,
    low_new_threshold: int = 2,
    consecutive_low_rounds: int = 2,
) -> dict[str, Any]:
    """Return a deterministic stopping hint from consecutive low-yield rounds.

    Incomplete rounds reset the streak because a failed source cannot establish
    that a search strategy has reached low marginal yield.
    """
    if low_new_threshold < 0:
        raise ValueError("low_new_threshold must be non-negative")
    if consecutive_low_rounds < 1:
        raise ValueError("consecutive_low_rounds must be at least 1")
    streak = 0
    for item in round_statistics:
        if not bool(item.get("complete", True)):
            streak = 0
            continue
        additions = int(item.get("unique_additions") or 0)
        streak = streak + 1 if additions <= low_new_threshold else 0
    reached = streak >= consecutive_low_rounds
    message = (
        "Consecutive citation-expansion rounds produced few unique additions; "
        "consider pausing after human review."
        if reached
        else "The configured consecutive low-yield threshold has not been reached."
    )
    return {
        "hint_reached": reached,
        "low_new_threshold": low_new_threshold,
        "required_consecutive_rounds": consecutive_low_rounds,
        "low_addition_streak": streak,
        "message": message,
        "disclaimer": SATURATION_DISCLAIMER,
    }


def expand_citations(
    seeds: Sequence[str],
    *,
    http_get: Any = urllib_get,
    directions: Iterable[str] = ("reference", "cited-by"),
    rounds: int = 1,
    per_page: int = 100,
    max_pages: int = 1,
    known_records: Sequence[Mapping[str, Any]] = (),
    checkpoint_store: CheckpointStore | None = None,
    low_new_threshold: int = 2,
    consecutive_low_rounds: int = 2,
) -> dict[str, Any]:
    """Expand citation metadata from DOI/OpenAlex seeds while preserving partial work."""
    if not seeds:
        raise ValueError("at least one seed is required")
    if rounds < 1:
        raise ValueError("rounds must be at least 1")
    if max_pages < 1:
        raise ValueError("max_pages must be at least 1")
    if not 1 <= per_page <= 200:
        raise ValueError("per_page must be between 1 and 200")
    selected_directions = _normalise_directions(directions)

    failures: list[dict[str, Any]] = []
    frontier: list[Mapping[str, Any]] = []
    known_keys: set[str] = set()
    for record in known_records:
        known_keys.update(_record_keys(record))

    seed_resume_count = 0
    for seed in sorted(set(str(item).strip() for item in seeds if str(item).strip())):
        try:
            seed_work, resumed = _resolve_seed(
                seed, http_get=http_get, checkpoint_store=checkpoint_store
            )
            seed_resume_count += int(resumed)
            frontier.append(seed_work)
            known_keys.update(_record_keys(seed_work))
        except Exception as exc:
            failures.append(_failure("resolve-seed", seed, 0, exc))

    frontier.sort(key=lambda item: normalize_openalex_id(item.get("id")))
    candidates_by_id: dict[str, dict[str, Any]] = {}
    candidate_keys: dict[str, str] = {}
    round_statistics: list[dict[str, Any]] = []

    for round_number in range(1, rounds + 1):
        if not frontier:
            break
        round_failures_before = len(failures)
        hits = 0
        unique_additions = 0
        duplicate_hits = 0
        known_hits = 0
        resumed_requests = 0
        new_frontier: dict[str, Mapping[str, Any]] = {}

        def ingest(work: Mapping[str, Any], relation: str, seed_id: str) -> None:
            nonlocal hits, unique_additions, duplicate_hits, known_hits
            hits += 1
            openalex_id = normalize_openalex_id(work.get("id"))
            if not openalex_id:
                failures.append(_failure(relation, seed_id, round_number, ValueError("work has no OpenAlex id")))
                return
            keys = _record_keys(work)
            if keys & known_keys:
                known_hits += 1
                return
            existing_id = next((candidate_keys[key] for key in sorted(keys) if key in candidate_keys), "")
            if existing_id:
                duplicate_hits += 1
                _merge_discovery(candidates_by_id[existing_id], relation, seed_id)
                return
            try:
                candidate = work_to_candidate(
                    work,
                    relation=relation,
                    seed_id=seed_id,
                    round_number=round_number,
                )
            except Exception as exc:
                failures.append(_failure(relation, seed_id, round_number, exc))
                return
            candidates_by_id[openalex_id] = candidate
            for key in keys:
                candidate_keys[key] = openalex_id
            new_frontier[openalex_id] = work
            unique_additions += 1

        for seed_work in frontier:
            seed_id = normalize_openalex_id(seed_work.get("id"))
            if not seed_id:
                failures.append(_failure("expand", "unknown", round_number, ValueError("seed has no OpenAlex id")))
                continue

            if "reference" in selected_directions:
                for batch_number, reference_ids in enumerate(_reference_batches(seed_work), start=1):
                    try:
                        url = build_references_url(reference_ids)
                        payload, resumed = _checkpoint_payload(
                            url=url,
                            operation=f"references:{seed_id}",
                            page=batch_number,
                            http_get=http_get,
                            checkpoint_store=checkpoint_store,
                        )
                        resumed_requests += int(resumed)
                        for referenced_work in _response_works(payload):
                            ingest(referenced_work, "reference", seed_id)
                    except Exception as exc:
                        failures.append(_failure("reference", seed_id, round_number, exc))

            if "cited-by" in selected_directions:
                cursor = "*"
                for page in range(1, max_pages + 1):
                    try:
                        url = build_cited_by_url(seed_id, cursor=cursor, per_page=per_page)
                        payload, resumed = _checkpoint_payload(
                            url=url,
                            operation=f"cited-by:{seed_id}",
                            page=page,
                            http_get=http_get,
                            checkpoint_store=checkpoint_store,
                        )
                        resumed_requests += int(resumed)
                        for citing_work in _response_works(payload):
                            ingest(citing_work, "cited-by", seed_id)
                        meta = payload.get("meta")
                        next_cursor = meta.get("next_cursor") if isinstance(meta, Mapping) else None
                        if not next_cursor:
                            break
                        cursor = str(next_cursor)
                    except Exception as exc:
                        failures.append(_failure("cited-by", seed_id, round_number, exc))
                        break

        round_failures = failures[round_failures_before:]
        round_statistics.append({
            "round": round_number,
            "frontier_count": len(frontier),
            "hits": hits,
            "unique_additions": unique_additions,
            "duplicate_hits": duplicate_hits,
            "known_hits": known_hits,
            "resumed_requests": resumed_requests,
            "failure_count": len(round_failures),
            "complete": not round_failures,
        })
        frontier = [new_frontier[key] for key in sorted(new_frontier)]

    candidates = sorted(
        candidates_by_id.values(),
        key=lambda item: (int(item["discovery_round"]), item["openalex_id"]),
    )
    return {
        "schema_version": "1.0",
        "metadata_only": True,
        "seeds": sorted(set(str(item).strip() for item in seeds if str(item).strip())),
        "directions": list(selected_directions),
        "candidates": candidates,
        "rounds": round_statistics,
        "failures": failures,
        "partial": bool(failures),
        "resumed_seed_requests": seed_resume_count,
        "saturation": analyze_saturation(
            round_statistics,
            low_new_threshold=low_new_threshold,
            consecutive_low_rounds=consecutive_low_rounds,
        ),
    }


class FixtureHttp:
    """Small ordered substring router for offline CLI fixtures."""

    def __init__(self, fixture_path: Path) -> None:
        document = json.loads(fixture_path.read_text(encoding="utf-8"))
        responses = document.get("responses") if isinstance(document, Mapping) else None
        if not isinstance(responses, list):
            raise ValueError("offline fixture must contain a responses list")
        self.responses = responses

    def __call__(self, url: str, headers: Mapping[str, str]) -> tuple[int, Mapping[str, str], bytes]:
        decoded = urllib.parse.unquote(url)
        for response in self.responses:
            if not isinstance(response, Mapping):
                continue
            marker = str(response.get("url_contains") or "")
            if marker and marker in decoded:
                status = int(response.get("status") or 200)
                payload = response.get("payload")
                return status, {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")
        raise RuntimeError(f"offline fixture has no response for {url}")


def _load_known(path: Path | None) -> list[Mapping[str, Any]]:
    if path is None:
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not all(isinstance(item, Mapping) for item in payload):
        raise ValueError("known-records JSON must be a list of objects")
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="append", required=True, help="DOI or OpenAlex work ID")
    parser.add_argument("--direction", choices=("both", "references", "cited-by"), default="both")
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--per-page", type=int, default=100)
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--low-new-threshold", type=int, default=2)
    parser.add_argument("--consecutive-low-rounds", type=int, default=2)
    parser.add_argument("--known-records", type=Path, help="optional JSON list of existing records")
    parser.add_argument("--checkpoint-dir", type=Path)
    parser.add_argument("--offline-fixture", type=Path, help="ordered JSON response fixture")
    parser.add_argument("--output", type=Path, help="write JSON here instead of stdout")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    directions = {
        "both": ("reference", "cited-by"),
        "references": ("reference",),
        "cited-by": ("cited-by",),
    }[args.direction]
    http_get: Any = FixtureHttp(args.offline_fixture) if args.offline_fixture else urllib_get
    store = CheckpointStore(args.checkpoint_dir) if args.checkpoint_dir else None
    try:
        result = expand_citations(
            args.seed,
            http_get=http_get,
            directions=directions,
            rounds=args.rounds,
            per_page=args.per_page,
            max_pages=args.max_pages,
            known_records=_load_known(args.known_records),
            checkpoint_store=store,
            low_new_threshold=args.low_new_threshold,
            consecutive_low_rounds=args.consecutive_low_rounds,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"citation expansion failed: {exc}", file=sys.stderr)
        return 2
    output = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    else:
        print(output, end="")
    return 1 if result["partial"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
