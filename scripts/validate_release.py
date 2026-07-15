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
EXPECTED_VERSION = "0.4.3"
UPSTREAM_DOWNLOADER_WORKFLOW_SHA256 = "130da3fa15ba45fc1524d659af1fd84e89aa2b5132d3aff15a86cc86c283d12e"
FORBIDDEN = {
    "private key": re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----"),
    "credential URL": re.compile(r"https?://[^/@\s]+:[^/@\s]+@"),
    "client wording": re.compile(r"(?:课题组|客户|老师|faculty\.cqu|frp-dog)", re.I),
}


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
    if workflow_hash != UPSTREAM_DOWNLOADER_WORKFLOW_SHA256:
        fail("Downloader upstream workflow reference differs from the pinned Nature Skill")
    if "references/upstream-workflow.md" not in downloader_manifest:
        fail("Downloader manifest does not route operational tasks to the upstream workflow")
    handoff_policy = downloader / "scripts" / "lib" / "handoff-policy.mjs"
    if not handoff_policy.is_file():
        fail("Downloader is missing the strict-publisher handoff policy")
    if "scripts/lib/handoff-policy.mjs" not in downloader_manifest:
        fail("Downloader manifest does not route strict publishers to the handoff policy")


def validate_profile() -> None:
    with (PLUGIN / "shared" / "journal-pool.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    active = [row for row in rows if row.get("active") == "true"]
    strict = [row for row in active if row.get("journal_tier") == "strict"]
    supplement = [row for row in active if row.get("journal_tier") == "supplement"]
    if (len(active), len(strict), len(supplement)) != (51, 43, 8):
        fail("journal profile counts must be 51 total, 43 strict, and 8 supplement")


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
