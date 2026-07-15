#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PLUGIN="$ROOT/plugins/lithium-battery-research"

export PYTHONDONTWRITEBYTECODE=1

python3 "$ROOT/scripts/validate_release.py"
python3 "$PLUGIN/shared/validate_profile.py"
python3 -m unittest discover -s "$PLUGIN/shared" -p "test_validate_profile.py" -v
python3 -m unittest discover -s "$PLUGIN/skills/finder/scripts/tests" -v
python3 -m unittest discover -s "$PLUGIN/skills/citation/tests" -v
python3 -m py_compile \
  "$PLUGIN/skills/downloader/scripts/configure_school.py" \
  "$PLUGIN/skills/downloader/scripts/extract_pdf_text.py" \
  "$PLUGIN/skills/downloader/scripts/finder_adapter.py" \
  "$PLUGIN/skills/downloader/src/"*.py
for script in "$PLUGIN/skills/downloader/scripts/"*.mjs "$PLUGIN/skills/downloader/scripts/lib/"*.mjs; do
  node --check "$script"
done
node --test "$PLUGIN/skills/downloader/tests/unit/"*.test.mjs
python3 -m unittest discover -s "$PLUGIN/skills/downloader/tests/python" -v
python3 -m unittest discover -s "$PLUGIN/skills/reader/tests" -v
python3 -m unittest discover -s "$PLUGIN/skills/tracker/tests" -v
python3 -m unittest discover -s "$PLUGIN/tests" -v
