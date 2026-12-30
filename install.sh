#!/usr/bin/env bash
# Copies each skill folder under ./skills/ into ~/.claude/skills/. Idempotent: existing folders are skipped (FORCE=1 to replace them).
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across FORCE=1.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)/skills"
dst="$HOME/.claude/skills"
preserve=(baseline.md)
mkdir -p "$dst"
n=0; skipped=(); stage=""
removing=0
# On failure, drop an unfinished stage, unless the old folder was already being deleted: then the
# stage holds the only complete copy (with baseline.md), so keep it and say where it is.
trap 'if [ -n "$stage" ]; then if [ "$removing" = 1 ]; then echo "install: could not replace $target; the new copy with your baseline.md is in $stage" >&2; else rm -rf "$stage"; fi; fi' EXIT
for d in "$src"/*/; do
  name="$(basename "$d")"
  target="$dst/$name"
  if [ -e "$target" ] && [ "${FORCE:-0}" != "1" ]; then skipped+=("$name"); continue; fi
  # Stage the new copy beside the old one and swap it in only once it is complete, so a failed
  # copy (disk full, permissions) leaves the installed skill and its baseline.md untouched.
  stage="$dst/.$name.installing"
  prev=""
  if [ -e "$stage" ]; then prev="$stage.prev-$(date +%Y%m%d%H%M%S)"; mv "$stage" "$prev"; echo "$name: an earlier unfinished install was moved to $prev" >&2; fi
  cp -R "$d" "$stage"
  find "$stage" \( -name __pycache__ -o -name .pytest_cache \) -type d -prune -exec rm -rf {} +
  for k in "${preserve[@]}"; do
    if [ -f "$target/$k" ]; then cp -p "$target/$k" "$stage/$k"
    elif [ -n "$prev" ] && [ -f "$prev/$k" ]; then cp -p "$prev/$k" "$stage/$k"; fi
  done
  removing=1
  rm -rf "$target"
  mv "$stage" "$target"; stage=""; removing=0
  n=$((n+1))
done
echo "Installed $n skill(s) into $dst"
if [ "${#skipped[@]}" -gt 0 ]; then echo "Skipped (already present, FORCE=1 to replace): ${skipped[*]}"; fi
