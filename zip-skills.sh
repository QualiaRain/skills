#!/usr/bin/env bash
# Builds dist/<skill>.zip for every folder under ./skills/, with the skill folder as the ZIP root
# (the layout claude.ai / Cowork expect under Customize > Skills > Upload a skill).
set -euo pipefail
root="$(cd "$(dirname "$0")" && pwd)"
if ! command -v zip >/dev/null 2>&1; then
  echo "zip-skills.sh: needs the 'zip' command (on Windows, run zip-skills.ps1 instead)" >&2
  exit 1
fi
mkdir -p "$root/dist"
for d in "$root"/skills/*/; do
  name="$(basename "$d")"
  rm -f "$root/dist/$name.zip"
  # -y packs a link as a link, not the file it leads to, which can be a private one outside the pack.
  # zip still writes an archive when it cannot read a file, just without that file.
  (cd "$root/skills" && zip -qry "$root/dist/$name.zip" "$name" -x '*/__pycache__/*' '*/.pytest_cache/*' '*.pyc' '*/.DS_Store' '*/Thumbs.db' '*/baseline.md') ||
    { rm -f "$root/dist/$name.zip"; echo "zip-skills.sh: could not build dist/$name.zip" >&2; exit 1; }
  echo "built dist/$name.zip"
done
