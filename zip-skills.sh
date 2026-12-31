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
  (cd "$root/skills" && zip -qr "$root/dist/$name.zip" "$name" -x '*/__pycache__/*' '*/.pytest_cache/*' '*.pyc' '*/.DS_Store' '*/Thumbs.db' '*/baseline.md')
  echo "built dist/$name.zip"
done
