#!/usr/bin/env python3
"""Segment claims, search Crossref, filter a journal profile, and export citations."""

# Modified from the pinned nature-citation source by Lithium Battery Research
# Maintainers. Changes add lithium-battery scope and Finder integration.

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable


SHARED_DIR = Path(__file__).resolve().parents[3] / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))

from workflow_consent import ConsentError, validate_consent


CROSSREF_API = "https://api.crossref.org/works"
DEFAULT_PROFILE = Path(__file__).resolve().parents[3] / "shared" / "journal-pool.csv"
EXPORT_FORMATS = ("enw", "ris", "zotero-rdf", "rdf")
NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "z": "http://www.zotero.org/namespaces/export#",
    "dcterms": "http://purl.org/dc/terms/",
    "bib": "http://purl.org/net/biblio#",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "prism": "http://prismstandard.org/namespaces/1.2/basic/",
}
for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)


@dataclass(frozen=True)
class Journal:
    journal: str
    issn: str
    journal_tier: str
    cas_zone_candidate: str
    topic_tags: str


@dataclass(frozen=True)
class Segment:
    id: str
    text: str
    search_query: str
    order: int


@dataclass
class Candidate:
    title: str
    journal: str
    journal_tier: str
    cas_zone_candidate: str
    year: str
    date: str
    doi: str
    url: str
    volume: str
    issue: str
    start_page: str
    end_page: str
    issn: str
    authors: list[str]
    abstract: str
    work_type: str
    score: float
    source_query: str
    support_grade: str = "metadata-only candidate"

    @property
    def key(self) -> str:
        return self.doi.casefold() if self.doi else f"{normalize_title(self.title)}|{normalize_title(self.journal)}"

    @property
    def identifier_url(self) -> str:
        return f"https://doi.org/{self.doi}" if self.doi else self.url

    @property
    def pages(self) -> str:
        if self.start_page and self.end_page:
            return f"{self.start_page}-{self.end_page}"
        return self.start_page

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["identifier_url"] = self.identifier_url
        return payload


class JournalScope:
    def __init__(self, journals: Iterable[Journal]) -> None:
        self.journals = list(journals)
        self.by_title = {normalize_title(item.journal): item for item in self.journals}
        self.by_issn = {normalize_issn(item.issn): item for item in self.journals if item.issn}

    def match(self, journal: str, issns: Iterable[str] = ()) -> Journal | None:
        match = self.by_title.get(normalize_title(journal))
        if match:
            return match
        for issn in issns:
            match = self.by_issn.get(normalize_issn(issn))
            if match:
                return match
        return None


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", value)


def normalize_issn(value: str) -> str:
    return (value or "").strip().upper()


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", value).strip()


def first(values: list[Any] | None) -> str:
    if not values:
        return ""
    return values[0] if isinstance(values[0], str) else ""


def load_journal_scope(path: Path, strict_only: bool = False) -> JournalScope:
    required = {
        "journal",
        "issn",
        "journal_tier",
        "cas_zone_candidate",
        "warning_status",
        "active",
        "topic_tags",
    }
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if not required.issubset(reader.fieldnames or []):
            missing = sorted(required.difference(reader.fieldnames or []))
            raise ValueError(f"journal profile missing columns: {', '.join(missing)}")
        journals = []
        for row in reader:
            if row["active"].casefold() != "true":
                continue
            if not row["warning_status"].startswith("clear-through-"):
                continue
            if strict_only and row["journal_tier"] != "strict":
                continue
            journals.append(
                Journal(
                    journal=row["journal"].strip(),
                    issn=normalize_issn(row["issn"]),
                    journal_tier=row["journal_tier"].strip(),
                    cas_zone_candidate=row["cas_zone_candidate"].strip(),
                    topic_tags=row["topic_tags"].strip(),
                )
            )
    if not journals:
        raise ValueError("journal profile contains no active journals for the requested scope")
    return JournalScope(journals)


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text.strip())
    if not text:
        return []
    return [part.strip() for part in re.split(r"(?<=[.!?。！？])\s+|(?<=[。！？])", text) if part.strip()]


def query_from_claim(text: str, max_terms: int = 24) -> str:
    text = re.sub(r"\[[^]]+]|\([A-Za-z]+ et al\.,? \d{4}\)", " ", clean_text(text))
    terms = re.findall(r"[A-Za-z0-9]+(?:[-+][A-Za-z0-9]+)*|[\u4e00-\u9fff]+", text)
    stop = {
        "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is",
        "it", "of", "on", "or", "that", "the", "this", "to", "was", "were", "with",
    }
    selected = [term for term in terms if term.casefold() not in stop]
    return " ".join(selected[:max_terms]) or clean_text(text)[:240]


def fallback_query(text: str) -> str:
    terms = query_from_claim(text, max_terms=12).split()
    return " ".join(terms[:8])


def segment_text(text: str) -> list[Segment]:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    raw: list[str] = []
    for paragraph in re.split(r"\n\s*\n+", normalized):
        paragraph = paragraph.strip()
        if not paragraph or paragraph.startswith("#"):
            continue
        raw.extend(split_sentences(paragraph))
    segments = []
    for value in raw:
        value = clean_text(value)
        if len(value) < 10:
            continue
        segments.append(
            Segment(
                id=f"S{len(segments) + 1:03d}",
                text=value,
                search_query=query_from_claim(value),
                order=len(segments) + 1,
            )
        )
    return segments


def date_parts(item: dict[str, Any]) -> list[int]:
    for key in ("published-print", "published-online", "published", "issued"):
        parts = item.get(key, {}).get("date-parts")
        if parts and parts[0]:
            return parts[0]
    return []


def publication_date(item: dict[str, Any]) -> tuple[str, str]:
    parts = date_parts(item)
    if not parts:
        return "", ""
    year = str(parts[0])
    date = f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}" if len(parts) > 2 else year
    return year, date


def author_name(author: dict[str, Any]) -> str:
    family = clean_text(author.get("family", ""))
    given = clean_text(author.get("given", ""))
    if family and given:
        return f"{family}, {given}"
    return family or given or clean_text(author.get("name", ""))


def split_pages(item: dict[str, Any]) -> tuple[str, str]:
    page = clean_text(item.get("page", "") or item.get("article-number", ""))
    if not page:
        return "", ""
    if "-" in page:
        return tuple(part.strip() for part in page.split("-", 1))
    return page, ""


def candidate_from_crossref(
    item: dict[str, Any], source_query: str, scope: JournalScope
) -> Candidate | None:
    journal_name = clean_text(first(item.get("container-title")))
    issns = [normalize_issn(value) for value in item.get("ISSN", []) if isinstance(value, str)]
    journal = scope.match(journal_name, issns)
    if journal is None:
        return None
    title = clean_text(first(item.get("title")))
    if not title:
        return None
    year, date = publication_date(item)
    start_page, end_page = split_pages(item)
    authors = [author_name(author) for author in item.get("author", [])]
    return Candidate(
        title=title,
        journal=journal.journal,
        journal_tier=journal.journal_tier,
        cas_zone_candidate=journal.cas_zone_candidate,
        year=year,
        date=date,
        doi=clean_text(item.get("DOI", "")),
        url=clean_text(item.get("URL", "")),
        volume=clean_text(item.get("volume", "")),
        issue=clean_text(item.get("issue", "")),
        start_page=start_page,
        end_page=end_page,
        issn=journal.issn,
        authors=[author for author in authors if author],
        abstract=clean_text(item.get("abstract", "")),
        work_type=clean_text(item.get("type", "")),
        score=float(item.get("score", 0.0) or 0.0),
        source_query=source_query,
    )


def request_json(url: str, mailto: str | None = None) -> dict[str, Any]:
    agent = "codex-lithium-battery-citation/0.1"
    if mailto:
        agent += f" (mailto:{mailto})"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": agent})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def retry(action: Callable[[], Any], attempts: int) -> Any:
    error: Exception | None = None
    for index in range(max(0, attempts) + 1):
        try:
            return action()
        except Exception as exc:
            error = exc
            if index < attempts:
                time.sleep(min(2 ** index, 8))
    raise error or RuntimeError("request failed")


def fetch_crossref(
    query: str,
    rows: int,
    mailto: str | None,
    from_year: int | None,
    to_year: int | None,
) -> list[dict[str, Any]]:
    filters = ["type:journal-article"]
    if from_year:
        filters.append(f"from-pub-date:{from_year}-01-01")
    if to_year:
        filters.append(f"until-pub-date:{to_year}-12-31")
    params = {
        "query.bibliographic": query,
        "rows": str(rows),
        "filter": ",".join(filters),
        "sort": "relevance",
        "order": "desc",
    }
    if mailto:
        params["mailto"] = mailto
    payload = request_json(f"{CROSSREF_API}?{urllib.parse.urlencode(params)}", mailto)
    return payload.get("message", {}).get("items", [])


def fetch_crossref_doi(doi: str, mailto: str | None) -> dict[str, Any]:
    encoded = urllib.parse.quote(clean_doi(doi), safe="")
    params = f"?{urllib.parse.urlencode({'mailto': mailto})}" if mailto else ""
    payload = request_json(f"{CROSSREF_API}/{encoded}{params}", mailto)
    return payload.get("message", {})


def clean_doi(value: str) -> str:
    value = clean_text(value)
    return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value, flags=re.IGNORECASE)


def dedupe(candidates: Iterable[Candidate]) -> list[Candidate]:
    output = []
    seen = set()
    for candidate in candidates:
        if candidate.key and candidate.key not in seen:
            seen.add(candidate.key)
            output.append(candidate)
    return output


def search_segment(
    segment: Segment, args: argparse.Namespace, scope: JournalScope
) -> tuple[list[Candidate], list[dict[str, str]]]:
    candidates: list[Candidate] = []
    errors: list[dict[str, str]] = []
    queries = [segment.search_query, fallback_query(segment.text)]
    for query in dict.fromkeys(value for value in queries if value):
        try:
            items = retry(
                lambda: fetch_crossref(query, args.rows, args.mailto, args.from_year, args.to_year),
                args.max_retries,
            )
        except Exception as exc:
            errors.append({"segment_id": segment.id, "query": query, "error": str(exc)})
            continue
        candidates.extend(
            candidate
            for item in items
            if (candidate := candidate_from_crossref(item, query, scope)) is not None
        )
        candidates = dedupe(candidates)
        if candidates:
            break
    return candidates[: args.per_segment], errors


def ris_record(item: Candidate) -> str:
    lines = ["TY  - JOUR"]
    fields = [("TI", item.title), *[("AU", author) for author in item.authors], ("T2", item.journal),
              ("JO", item.journal), ("PY", item.year), ("Y1", item.date), ("VL", item.volume),
              ("IS", item.issue), ("SP", item.start_page), ("EP", item.end_page), ("DO", item.doi),
              ("UR", item.identifier_url), ("SN", item.issn)]
    lines.extend(f"{tag}  - {clean_text(value)}" for tag, value in fields if value)
    lines.extend(["N1  - Metadata-only candidate; verify evidence before citing.", "ER  -"])
    return "\n".join(lines)


def enw_record(item: Candidate) -> str:
    lines = ["%0 Journal Article", f"%T {item.title}"]
    lines.extend(f"%A {author}" for author in item.authors)
    fields = [("%J", item.journal), ("%D", item.year), ("%V", item.volume), ("%N", item.issue),
              ("%P", item.pages), ("%R", item.doi), ("%U", item.identifier_url), ("%@", item.issn)]
    lines.extend(f"{tag} {clean_text(value)}" for tag, value in fields if value)
    lines.append("%Z Metadata-only candidate; verify evidence before citing.")
    return "\n".join(lines)


def split_author(value: str) -> tuple[str, str]:
    if "," in value:
        family, given = value.split(",", 1)
        return family.strip(), given.strip()
    parts = value.split()
    return (parts[-1], " ".join(parts[:-1])) if parts else ("", "")


def zotero_rdf(candidates: Iterable[Candidate]) -> str:
    root = ET.Element(ET.QName(NS["rdf"], "RDF"))
    journals: dict[str, Candidate] = {}
    for item in candidates:
        article_key = item.identifier_url or f"urn:citation:{normalize_title(item.title)}:{normalize_title(item.journal)}"
        journal_key = f"urn:journal:{normalize_title(item.journal)}:{normalize_issn(item.issn)}"
        journals.setdefault(journal_key, item)
        article = ET.SubElement(root, ET.QName(NS["bib"], "Article"), {ET.QName(NS["rdf"], "about"): article_key})
        ET.SubElement(article, ET.QName(NS["z"], "itemType")).text = "journalArticle"
        ET.SubElement(article, ET.QName(NS["dcterms"], "isPartOf"), {ET.QName(NS["rdf"], "resource"): journal_key})
        ET.SubElement(article, ET.QName(NS["dc"], "title")).text = item.title
        if item.date or item.year:
            ET.SubElement(article, ET.QName(NS["dc"], "date")).text = item.date or item.year
        if item.doi:
            ET.SubElement(article, ET.QName(NS["dc"], "identifier")).text = f"DOI {item.doi}"
        if item.pages:
            ET.SubElement(article, ET.QName(NS["bib"], "pages")).text = item.pages
        if item.authors:
            authors = ET.SubElement(article, ET.QName(NS["bib"], "authors"))
            sequence = ET.SubElement(authors, ET.QName(NS["rdf"], "Seq"))
            for name in item.authors:
                entry = ET.SubElement(sequence, ET.QName(NS["rdf"], "li"))
                person = ET.SubElement(entry, ET.QName(NS["foaf"], "Person"))
                family, given = split_author(name)
                if family:
                    ET.SubElement(person, ET.QName(NS["foaf"], "surname")).text = family
                if given:
                    ET.SubElement(person, ET.QName(NS["foaf"], "givenName")).text = given
    for key, item in journals.items():
        journal = ET.SubElement(root, ET.QName(NS["bib"], "Journal"), {ET.QName(NS["rdf"], "about"): key})
        ET.SubElement(journal, ET.QName(NS["dc"], "title")).text = item.journal
        if item.issn:
            ET.SubElement(journal, ET.QName(NS["prism"], "issn")).text = item.issn
        if item.volume:
            ET.SubElement(journal, ET.QName(NS["prism"], "volume")).text = item.volume
        if item.issue:
            ET.SubElement(journal, ET.QName(NS["prism"], "number")).text = item.issue
    ET.indent(root)
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def export_references(candidates: list[Candidate], path: Path, export_format: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if export_format == "ris":
        text = "\n\n".join(ris_record(item) for item in candidates)
    elif export_format == "zotero-rdf":
        text = zotero_rdf(candidates)
    else:
        text = "\n\n".join(enw_record(item) for item in candidates)
    path.write_text(text + ("\n" if text and not text.endswith("\n") else ""), encoding="utf-8")


def export_suffix(export_format: str) -> str:
    return {"enw": ".enw", "ris": ".ris", "zotero-rdf": ".rdf"}[export_format]


def read_lines(path: Path | None) -> list[str]:
    if path is None:
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]


def finder_dois(finder_dir: Path, consent_path: Path | None = None) -> list[str]:
    root = finder_dir.expanduser().resolve()
    try:
        validate_consent(root, "citation", consent_path)
    except ConsentError as exc:
        raise ValueError(f"Finder handoff is not authorized for Citation: {exc}") from exc
    ledger = root / "02-paper-ledger.csv"
    with ledger.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("Finder ledger has no header")
        records = list(reader)
    versions = {clean_text(row.get("schema_version", "")) for row in records}
    if versions - {"", "2.0"}:
        raise ValueError("Finder ledger uses an unsupported schema version")
    return list(dict.fromkeys(
        doi
        for row in records
        if clean_text(row.get("decision", "")).casefold() in {"include", "included"}
        if (doi := clean_doi(row.get("doi", "")))
    ))


def build_segments(args: argparse.Namespace) -> list[Segment]:
    text_parts = list(args.text or [])
    if args.text_file:
        text_parts.append(args.text_file.read_text(encoding="utf-8"))
    segments = segment_text("\n\n".join(text_parts))
    claims = [*(args.claim or []), *read_lines(args.claim_file)]
    for claim in claims:
        claim = clean_text(claim)
        if claim:
            segments.append(Segment(f"S{len(segments) + 1:03d}", claim, query_from_claim(claim), len(segments) + 1))
    return segments


def write_artifacts(
    outdir: Path,
    segments: list[Segment],
    mapping: list[dict[str, Any]],
    references: list[Candidate],
    errors: list[dict[str, str]],
    strict_only: bool,
) -> None:
    payload = {
        "scope": "strict" if strict_only else "strict+supplement",
        "segments": [asdict(segment) for segment in segments],
        "mapping": mapping,
        "references": [item.to_dict() for item in references],
        "errors": errors,
        "evidence_gate": "Metadata-only candidates require abstract or full-text review before citation.",
    }
    (outdir / "citation-map.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Citation Map", "", "All discovered records remain `metadata-only candidate` until evidence review.", ""]
    for entry in mapping:
        lines.extend([f"## {entry['segment_id']}", "", entry["segment_text"], ""])
        if not entry["references"]:
            lines.extend(["- No in-scope candidate found.", ""])
        for item in entry["references"]:
            lines.extend([f"- {item['title']}. *{item['journal']}* ({item['year']}). {item['identifier_url']}", "  - Support: metadata-only candidate"])
        lines.append("")
    (outdir / "citation-map.md").write_text("\n".join(lines), encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text", action="append")
    parser.add_argument("--text-file", type=Path)
    parser.add_argument("--claim", action="append")
    parser.add_argument("--claim-file", type=Path)
    parser.add_argument("--doi", action="append")
    parser.add_argument("--doi-file", type=Path)
    parser.add_argument("--finder-dir", type=Path)
    parser.add_argument("--workflow-consent", type=Path)
    parser.add_argument("--journal-profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--strict-only", action="store_true")
    parser.add_argument("--from-year", type=int)
    parser.add_argument("--to-year", type=int)
    parser.add_argument("--rows", type=int, default=40)
    parser.add_argument("--per-segment", type=int, default=3)
    parser.add_argument("--mailto")
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--sleep", type=float, default=0.3)
    parser.add_argument("--outdir", type=Path, required=True)
    parser.add_argument("--format", choices=EXPORT_FORMATS, default="enw")
    parser.add_argument("--output-file", type=Path)
    parser.add_argument("--with-artifacts", action="store_true")
    args = parser.parse_args(argv)
    args.format = "zotero-rdf" if args.format == "rdf" else args.format
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.from_year and args.to_year and args.from_year > args.to_year:
        print("ERROR: --from-year must not be later than --to-year", file=sys.stderr)
        return 2
    segments = build_segments(args)
    dois = [*(args.doi or []), *read_lines(args.doi_file)]
    if args.finder_dir:
        try:
            dois.extend(finder_dois(args.finder_dir, args.workflow_consent))
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    if not segments and not dois:
        print("ERROR: provide text, claim, DOI, or an authorized Finder directory", file=sys.stderr)
        return 2
    try:
        scope = load_journal_scope(args.journal_profile, args.strict_only)
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    args.outdir.mkdir(parents=True, exist_ok=True)
    mapping: list[dict[str, Any]] = []
    references: list[Candidate] = []
    errors: list[dict[str, str]] = []
    for segment in segments:
        candidates, failures = search_segment(segment, args, scope)
        references.extend(candidates)
        errors.extend(failures)
        mapping.append(
            {
                "segment_id": segment.id,
                "segment_text": segment.text,
                "search_query": segment.search_query,
                "references": [item.to_dict() for item in candidates],
            }
        )
        if args.sleep:
            time.sleep(args.sleep)
    for doi in dict.fromkeys(clean_doi(value) for value in dois if clean_doi(value)):
        try:
            item = retry(lambda: fetch_crossref_doi(doi, args.mailto), args.max_retries)
        except Exception as exc:
            errors.append({"doi": doi, "error": str(exc)})
            continue
        candidate = candidate_from_crossref(item, f"doi:{doi}", scope)
        if candidate:
            references.append(candidate)
        else:
            errors.append({"doi": doi, "error": "record is outside the configured journal scope"})
    references = dedupe(references)
    if args.output_file is None:
        output_path = args.outdir / f"references{export_suffix(args.format)}"
    else:
        output_path = args.output_file
    if args.output_file is not None and not output_path.is_absolute():
        output_path = args.outdir / output_path
    export_references(references, output_path, args.format)
    if args.with_artifacts:
        write_artifacts(args.outdir, segments, mapping, references, errors, args.strict_only)
    print(f"export={output_path.resolve()}")
    print(f"segments={len(segments)} references={len(references)} errors={len(errors)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
