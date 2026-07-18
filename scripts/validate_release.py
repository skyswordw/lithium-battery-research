#!/usr/bin/env python3
"""Validate the public marketplace layout without external dependencies."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "lithium-battery-research"
EXPECTED_SKILLS = {"finder", "citation", "downloader", "reader", "tracker"}
EXPECTED_VERSION = "0.4.6"
DOWNLOADER_SAFE_WORKFLOW_SHA256 = "91b01ea99289ceb46ea3716e70c53a547ce68daeed152c779e73bf2ec99cecb6"
UPSTREAM_READER_COMMIT = "3f03388dc4c183ec0acc92176fcbf3f9b504041e"
UPSTREAM_READER_HASH_MANIFEST_SHA256 = "fadd4f779d548c0503f0671d0c9671b5b9f2ec6f100fcf379691c0161db60e28"
FORBIDDEN = {
    "private key": re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    "credential URL": re.compile(r"https?://[^/@\s]+:[^/@\s]+@"),
    "client wording": re.compile(r"(?:课题组|客户|老师|faculty\.cqu|frp-dog)", re.I),
    "client institution": re.compile(r"(?:重庆大学|\bCQU\b|cas\.cqu\.edu\.cn)", re.I),
}

CITATION_MODIFIED_FILES = (
    "SKILL.md",
    "references/script-usage.md",
    "scripts/citation.py",
    "static/core/principles.md",
    "static/core/workflow.md",
)


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"invalid JSON {path.relative_to(ROOT)}: {exc}")


def validate_marketplace() -> None:
    marketplace = load_json(ROOT / ".agents" / "plugins" / "marketplace.json")
    if marketplace.get("name") != "lithium-battery-research":
        fail("unexpected marketplace name")
    entries = marketplace.get("plugins", [])
    if len(entries) != 1 or entries[0].get("name") != "lithium-battery-research":
        fail("marketplace must expose exactly one lithium-battery-research plugin")
    if entries[0].get("source", {}).get("path") != "./plugins/lithium-battery-research":
        fail("marketplace plugin source path is invalid")


def validate_plugin() -> None:
    manifest = load_json(PLUGIN / ".codex-plugin" / "plugin.json")
    if manifest.get("name") != "lithium-battery-research":
        fail("plugin manifest name does not match its directory")
    version = str(manifest.get("version", ""))
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail("public release version must be stable semver without a cachebuster")
    if version != EXPECTED_VERSION:
        fail(f"plugin version must be {EXPECTED_VERSION}")
    finder_manifest = (PLUGIN / "skills" / "finder" / "manifest.yaml").read_text(encoding="utf-8")
    if not re.search(rf"(?m)^version:\s*{re.escape(version)}\s*$", finder_manifest):
        fail("Finder manifest version does not match plugin version")
    finder_script = (PLUGIN / "skills" / "finder" / "scripts" / "finder.py").read_text(encoding="utf-8")
    expected_code_version = f'"code_version": "finder-v{version}"'
    if expected_code_version not in finder_script:
        fail("Finder run code version does not match plugin version")
    skills = {path.parent.name for path in (PLUGIN / "skills").glob("*/SKILL.md")}
    if skills != EXPECTED_SKILLS:
        fail(f"unexpected Skill set: {sorted(skills)}")
    for name in sorted(skills):
        text = (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        match = re.match(r"^---\n(.*?)\n---\n", text, re.S)
        if not match or not re.search(rf"^name:\s*{re.escape(name)}\s*$", match.group(1), re.M):
            fail(f"invalid Skill frontmatter for {name}")

    downloader = PLUGIN / "skills" / "downloader"
    downloader_manifest = (downloader / "manifest.yaml").read_text(encoding="utf-8")
    if not re.search(rf"(?m)^version:\s*{re.escape(version)}\s*$", downloader_manifest):
        fail("Downloader manifest version does not match plugin version")
    upstream_workflow = downloader / "references" / "upstream-workflow.md"
    if not upstream_workflow.is_file():
        fail("Downloader is missing the pinned upstream workflow reference")
    workflow_hash = hashlib.sha256(upstream_workflow.read_bytes()).hexdigest()
    if workflow_hash != DOWNLOADER_SAFE_WORKFLOW_SHA256:
        fail("Downloader safe workflow reference differs from the reviewed release candidate")
    if "references/upstream-workflow.md" not in downloader_manifest:
        fail("Downloader manifest does not route operational tasks to the upstream workflow")
    handoff_policy = downloader / "scripts" / "lib" / "handoff-policy.mjs"
    if not handoff_policy.is_file():
        fail("Downloader is missing the strict-publisher handoff policy")
    if "scripts/lib/handoff-policy.mjs" not in downloader_manifest:
        fail("Downloader manifest does not route strict publishers to the handoff policy")
    if (downloader / "data" / "schools.yaml").exists():
        fail("Downloader must not distribute institution login presets")
    if (downloader / "scripts" / "lib" / "anti-bot.mjs").exists():
        fail("Downloader must not distribute automatic challenge interaction")
    downloader_skill = (downloader / "SKILL.md").read_text(encoding="utf-8")
    if "--experimental-cdp" not in downloader_skill:
        fail("Downloader must disclose and gate the unpinned CDP runtime")

    citation = PLUGIN / "skills" / "citation"
    for relative in CITATION_MODIFIED_FILES:
        text = (citation / relative).read_text(encoding="utf-8")
        if "Modified from the pinned" not in text:
            fail(f"Citation derivative is missing a modification notice: {relative}")

    for skill_name in ("reader", "tracker"):
        skill_manifest = (PLUGIN / "skills" / skill_name / "manifest.yaml").read_text(encoding="utf-8")
        if not re.search(rf"(?m)^version:\s*{re.escape(version)}\s*$", skill_manifest):
            fail(f"{skill_name.title()} manifest version does not match plugin version")

    reader = PLUGIN / "skills" / "reader"
    pinned = reader / "references" / "upstream" / f"nature-skills-{UPSTREAM_READER_COMMIT}"
    hash_manifest = pinned / "HASHES.sha256"
    if not hash_manifest.is_file():
        fail("Reader is missing its pinned Nature workflow hash manifest")
    if hashlib.sha256(hash_manifest.read_bytes()).hexdigest() != UPSTREAM_READER_HASH_MANIFEST_SHA256:
        fail("Reader upstream hash manifest differs from the reviewed Nature commit")
    entries: list[tuple[str, str]] = []
    for line in hash_manifest.read_text(encoding="utf-8").splitlines():
        parts = line.split("  ", 1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            fail("Reader upstream hash manifest is malformed")
        entries.append((parts[0], parts[1]))
    retained = sorted(path.relative_to(pinned).as_posix() for path in pinned.rglob("*") if path.is_file() and path != hash_manifest)
    if len(entries) != 15 or sorted(path for _, path in entries) != retained:
        fail("Reader pinned Nature workflow must contain exactly the reviewed 15 files")
    for expected, relative in entries:
        if hashlib.sha256((pinned / relative).read_bytes()).hexdigest() != expected:
            fail(f"Reader pinned upstream file changed: {relative}")


def validate_profile() -> None:
    with (PLUGIN / "shared" / "journal-pool-2025.2.csv").open(encoding="utf-8", newline="") as handle:
        current_rows = list(csv.DictReader(handle))
    current_active = [row for row in current_rows if row.get("active") == "true"]
    default = [row for row in current_active if row.get("priority") == "default"]
    preferred = [row for row in current_active if row.get("priority") == "preferred"]
    if (len(current_active), len(default), len(preferred)) != (51, 51, 0):
        fail("current journal profile must contain 51 flat default journals")

    with (PLUGIN / "shared" / "journal-pool.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    active = [row for row in rows if row.get("active") == "true"]
    strict = [row for row in active if row.get("journal_tier") == "strict"]
    supplement = [row for row in active if row.get("journal_tier") == "supplement"]
    if (len(active), len(strict), len(supplement)) != (51, 43, 8):
        fail("legacy journal profile counts must remain 51 total, 43 strict, and 8 supplement")


def validate_privacy() -> None:
    suffixes = {".csv", ".json", ".md", ".py", ".sh", ".txt", ".yaml", ".yml"}
    for path in sorted(PLUGIN.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in suffixes:
            continue
        if "tests" in path.parts or path.name.startswith("test_"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for label, pattern in FORBIDDEN.items():
            if pattern.search(text):
                fail(f"{label} found in {path.relative_to(ROOT)}")


def main() -> None:
    validate_marketplace()
    validate_plugin()
    validate_profile()
    validate_privacy()
    print("Public release structure is valid.")


if __name__ == "__main__":
    main()
