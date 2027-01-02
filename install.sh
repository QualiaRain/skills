#!/usr/bin/env bash
# Copies each skill folder under ./skills/ into ~/.claude/skills/. Idempotent: existing folders are skipped (FORCE=1 to replace them).
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across FORCE=1.
# A replaced folder is moved to .installing/replaced-<time>/, not deleted: it may hold rows that were added to
# a file the pack ships (games.md), or be a skill of your own that only shares the name.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)/skills"
dst="$HOME/.claude/skills"
# New copies are built here. Claude Code loads every folder directly under skills/, even a hidden one,
# but looks no deeper, so an unfinished copy in here is never picked up as a second copy of the skill.
work="$dst/.installing"
preserve=(baseline.md)
stamp="$(date -u +%Y%m%d%H%M%S)-$$"  # UTC: local time jumps back when summer time ends, and the newest must sort last
mkdir -p "$dst"
if [ "$src" -ef "$dst" ]; then echo "$dst is the skills folder of this clone, so there is nothing to install."; exit 0; fi
replaced="$work/replaced-$stamp"
n=0; skipped=(); stage=""; doing=""
# On failure, drop the unfinished stage; the installed folder is still in place, or is put back.
on_exit() {
  if [ -n "$doing" ]; then echo "install: $doing was not replaced. Fix the problem, then run the same command again." >&2; fi
  if [ -n "$stage" ]; then
    if { [ -e "$replaced/$name" ] || [ -L "$replaced/$name" ]; } && [ ! -e "$target" ]; then
      mv "$replaced/$name" "$target" || echo "install: the copy you had is in $replaced/$name" >&2
    fi
    rm -rf "$stage"
  fi
  rmdir "$replaced" 2>/dev/null || true
  if [ -d "$replaced" ]; then echo "The folders this run replaced are in $replaced (delete it once you have copied over anything you added to them)" >&2; fi
  rmdir "$work" 2>/dev/null || true  # only if nothing is left in it
}
trap on_exit EXIT
for d in "$src"/*/; do
  name="$(basename "$d")"
  target="$dst/$name"
  # -L: a link whose target is away for now (an unmounted drive) is an installed skill too.
  if { [ -e "$target" ] || [ -L "$target" ]; } && [ "${FORCE:-0}" != "1" ]; then skipped+=("$name"); continue; fi
  doing="$name"
  # Build the new copy first and swap it in only once it is complete, so a failed copy (disk full,
  # permissions) leaves the installed skill and its baseline.md untouched.
  mkdir -p "$work"
  # What failed runs left behind, oldest first. The previous version of this script kept its copies in
  # the first two places.
  left=("$dst/.$name.installing.prev-"* "$dst/.$name.installing" "$work/$name.prev-"*)
  # The last run's stage may hold the only baseline.md. Set it aside, never delete it, under a name every
  # later run searches until one succeeds.
  if [ -e "$work/$name" ]; then mv "$work/$name" "$work/$name.prev-$stamp"; left+=("$work/$name.prev-$stamp"); fi
  stage="$work/$name"  # from here on it is this run's own, so on_exit may delete it
  cp -R "$d" "$stage"
  chmod -R u+w "$stage"  # a read-only pack gives read-only folders, and those can't be moved to another folder
  find "$stage" \( -name __pycache__ -o -name .pytest_cache \) -type d -prune -exec rm -rf {} +
  for k in "${preserve[@]}"; do
    from=""
    # The last match wins: the installed copy, or else the newest leftover that has the file.
    for s in "${left[@]}" "$target"; do if [ -f "$s/$k" ]; then from="$s/$k"; fi; done
    if [ -z "$from" ]; then continue; fi
    # Copied under another name first, so a run cut off here can't leave half a file for the next one to use.
    cp -p "$from" "$stage/$k.part"
    mv "$stage/$k.part" "$stage/$k"
    if [ "$from" != "$target/$k" ]; then echo "$name: $k was missing, so it was taken from an earlier unfinished install" >&2; fi
  done
  if [ -e "$target" ] || [ -L "$target" ]; then mkdir -p "$replaced"; mv "$target" "$replaced/$name"; fi
  mv "$stage" "$target"; stage=""; doing=""
  n=$((n+1))
  # Everything worth keeping is in place. Rename the leftovers so they are not searched again:
  # otherwise a baseline.md you delete later would come back on the next FORCE=1.
  i=0
  for s in "${left[@]}"; do
    if [ -d "$s" ]; then
      i=$((i+1)); old="$work/$name.old-$stamp-$i"
      mv "$s" "$old" || old="$s"
      note="delete it once the new copy works"
      for k in "${preserve[@]}"; do
        if [ -f "$old/$k" ] && ! cmp -s "$old/$k" "$target/$k"; then note="its $k is not the same as the installed one, so check it before you delete it"; fi
      done
      echo "$name: an earlier unfinished install is in $old; $note" >&2
    fi
  done
done
echo "Installed $n skill(s) into $dst"
if [ "${#skipped[@]}" -gt 0 ]; then echo "Skipped (already present, FORCE=1 to replace): ${skipped[*]}"; fi
