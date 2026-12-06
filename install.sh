#!/usr/bin/env bash
# Copies each skill folder under ./skills/ into ~/.claude/skills/. Idempotent: existing folders are skipped (FORCE=1 to replace them).
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across FORCE=1.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)/skills"
dst="$HOME/.claude/skills"
preserve=(baseline.md)
mkdir -p "$dst"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
n=0; skipped=()
for d in "$src"/*/; do
  name="$(basename "$d")"
  if [ -e "$dst/$name" ] && [ "${FORCE:-0}" != "1" ]; then skipped+=("$name"); continue; fi
  kept=()
  for k in "${preserve[@]}"; do
    if [ -f "$dst/$name/$k" ]; then mkdir -p "$tmp/$name"; cp -p "$dst/$name/$k" "$tmp/$name/$k"; kept+=("$k"); fi
  done
  rm -rf "$dst/$name"
  cp -R "$d" "$dst/$name"
  find "$dst/$name" \( -name __pycache__ -o -name .pytest_cache \) -type d -prune -exec rm -rf {} +
  for k in ${kept[@]+"${kept[@]}"}; do cp -p "$tmp/$name/$k" "$dst/$name/$k"; done
  n=$((n+1))
done
echo "Installed $n skill(s) into $dst"
if [ "${#skipped[@]}" -gt 0 ]; then echo "Skipped (already present, FORCE=1 to replace): ${skipped[*]}"; fi
