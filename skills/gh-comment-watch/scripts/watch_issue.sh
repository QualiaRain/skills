#!/usr/bin/env bash
# Event-driven watcher for a GitHub issue/PR thread.
#
# Emits ONE stdout line per NEW item from anyone other than the authenticated
# account, across THREE channels for a PR:
#   - conversation comments   (issues/{n}/comments)   seen-key: <id>     (bare)
#   - inline review comments  (pulls/{n}/comments)     seen-key: rc:<id>
#   - review submissions      (pulls/{n}/reviews)      seen-key: rv:<id>
# plus issue/PR state changes. For a plain ISSUE only the conversation channel
# and state are polled (the pulls/* endpoints don't exist; detected once up front
# so we don't 404 every cycle).
#
# When launched under the `Monitor` tool, each emitted line becomes a chat
# notification that re-invokes the agent to analyze and draft a reply (posting
# follows the gh-comment-watch autonomy rules: the owner's go by default).
#
# Baseline: the first SUCCESSFUL read of each channel records every item in it as
# seen and reports nothing, so an old discussion is not replayed as NEW. Which
# channels are baselined is kept in gcw-<slug>.base, written only after a read
# succeeds: a launch that dies before any read works baselines again next time,
# and one failing channel never silences new items on the channels that work. Dedup is by (channel,id) via a
# persistent seen-file, so an edited/old item never re-fires and a RESTARTED
# monitor (seen-file already present) still catches anything posted while it was
# down. Conversation-comment keys are bare; the two PR channels are prefixed so
# their separate id-spaces can never collide.
#
# Loop-safety: the authenticated account's OWN items are excluded, so a reply you
# post never re-triggers the watch. If that account cannot be resolved the
# script exits instead of watching with nothing excluded.
#
# Health: every API call is paginated. Errors are appended to gcw-<slug>.err and
# the gcw-<slug>.alive heartbeat is touched ONLY after a fully successful poll,
# so a stale heartbeat means "failing", not "quiet".
#
# Required env:
#   GCW_REPO     owner/repo  -- for a FORK PR this is the UPSTREAM repo, because
#                the PR object lives upstream (e.g. OWNER/REPO), NOT the fork
#   GCW_NUMBER   issue or PR number    (e.g. 4939)
# Optional env:
#   GCW_ME       account to exclude    (default = gh authenticated login)
#   GCW_DIR      state dir for seen/alive/err files (default = $TMPDIR or /tmp)
#   GCW_INTERVAL poll seconds          (default 60; keep >=30 for remote APIs)
set -u
: "${GCW_REPO:?set GCW_REPO=owner/repo}"
: "${GCW_NUMBER:?set GCW_NUMBER=issue-or-pr-number}"
DIR="${GCW_DIR:-${TMPDIR:-/tmp}}"
INT="${GCW_INTERVAL:-60}"
mkdir -p "$DIR"
slug="${GCW_REPO//\//_}-${GCW_NUMBER}"
SEEN="$DIR/gcw-$slug.seen"
ALIVE="$DIR/gcw-$slug.alive"
ERR="$DIR/gcw-$slug.err"
BASE="$DIR/gcw-$slug.base"
ME="${GCW_ME:-$(gh api user --jq .login 2>>"$ERR" | tr -d '\r\n ')}"
if [ -z "$ME" ]; then
  echo "gh-comment-watch: cannot resolve the account to exclude (gh api user failed; see $ERR). Set GCW_ME or fix gh auth." >&2
  exit 1
fi
export ME
# A baseline record only describes the seen-file it was written with. Without a seen-file (first
# launch, or a reset) any record left over is stale: trusting it would replay the whole thread as NEW.
OLD="$DIR/gcw-$slug.baselined"   # the previous version's record that its baseline was taken
[ -f "$SEEN" ] || rm -f "$BASE" "$OLD"
# Take over the old record once, then remove it so that it can't undo a later reset. A seen-file with
# no record at all may be a half-finished baseline, so it is baselined again (silently), not trusted.
if [ -f "$OLD" ]; then
  [ -f "$BASE" ] || printf 'conv\nrc\nrv\n' > "$BASE"
  rm -f "$OLD"
fi
touch "$SEEN" "$BASE"

# Detect once whether this number is a PR, so we skip pulls/* (404 on an issue).
is_pr=0
if gh api "repos/$GCW_REPO/pulls/$GCW_NUMBER" --jq .number >/dev/null 2>&1; then
  is_pr=1
fi

get_state(){ gh api "repos/$GCW_REPO/issues/$GCW_NUMBER" --jq .state 2>>"$ERR" | tr -d '\r\n '; }
state="$(get_state)"; [ -z "$state" ] && state=open

# Dedup a stream of "id<TAB>author<TAB>body" lines and emit the new ones.
#   $1 = seen-key prefix ("" = bare), $2 = human label, $3 = channel name
# Until the channel is baselined, new keys are recorded silently.
emit_new(){
  local pfx="$1" label="$2" chan="$3" id author body key quiet=0
  grep -qxF "$chan" "$BASE" 2>/dev/null || quiet=1
  while IFS=$'\t' read -r id author body; do
    id="$(printf '%s' "$id" | tr -d '\r\n ')"
    [ -z "$id" ] && continue
    key="$pfx$id"
    if ! grep -qxF "$key" "$SEEN" 2>/dev/null; then
      printf '%s\n' "$key" >> "$SEEN"
      [ "$quiet" = 1 ] && continue
      printf 'NEW %s on %s#%s by %s (id %s): %s\n' "$label" "$GCW_REPO" "$GCW_NUMBER" "$author" "$id" "$body"
    fi
  done
}

# Fetch every page of one endpoint, then dedup. Returns non-zero (and emits
# nothing) if the API call failed, so a half-read channel is never reported.
poll(){
  local url="$1" jq="$2" pfx="$3" label="$4" chan="$5" out
  if ! out="$(gh api --paginate "$url" --jq "$jq" 2>>"$ERR")"; then
    printf '%s poll failed: %s\n' "$(date -u +%FT%TZ)" "$url" >> "$ERR"
    return 1
  fi
  # The seen-file was deleted while this was running: that is a reset too, so take the baselines again.
  if [ ! -f "$SEEN" ]; then : > "$BASE"; : > "$SEEN"; fi
  [ -n "$out" ] && printf '%s\n' "$out" | emit_new "$pfx" "$label" "$chan"
  grep -qxF "$chan" "$BASE" 2>/dev/null || printf '%s\n' "$chan" >> "$BASE"
  return 0
}

while true; do
  ok=1

  # 1) Conversation comments (issue + PR conversation tab). Keys stay bare.
  poll "repos/$GCW_REPO/issues/$GCW_NUMBER/comments?per_page=100" \
    '.[] | select(.user.login != env.ME) | "\(.id)\t\(.user.login)\t\((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
    "" "COMMENT" conv || ok=0

  if [ "$is_pr" = 1 ]; then
    # 2) Inline review comments (line notes in the "Files changed" tab). Prefix rc:
    poll "repos/$GCW_REPO/pulls/$GCW_NUMBER/comments?per_page=100" \
      '.[] | select(.user.login != env.ME) | "\(.id)\t\(.user.login)\t\(.path // "?"):\(.line // .original_line // 0) \((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
      "rc:" "REVIEW COMMENT" rc || ok=0

    # 3) Review submissions (APPROVED / CHANGES_REQUESTED / a review summary body).
    #    Skip the empty "COMMENTED" wrapper GitHub auto-creates to hold inline notes.
    poll "repos/$GCW_REPO/pulls/$GCW_NUMBER/reviews?per_page=100" \
      '.[] | select(.user.login != env.ME) | select(((.body // "") | length > 0) or (.state == "APPROVED") or (.state == "CHANGES_REQUESTED") or (.state == "DISMISSED")) | "\(.id)\t\(.user.login)\t[\(.state)] \((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
      "rv:" "REVIEW" rv || ok=0
  fi

  # 4) State flip (closed / merged / reopened).
  cur="$(get_state)"
  if [ -z "$cur" ]; then
    ok=0
  elif [ "$cur" != "$state" ]; then
    printf 'STATE changed on %s#%s: %s -> %s\n' "$GCW_REPO" "$GCW_NUMBER" "$state" "$cur"
    state="$cur"
  fi

  # Heartbeat only after a fully successful poll (mtime checked by the backstop).
  [ "$ok" = 1 ] && : > "$ALIVE"

  sleep "$INT"
done
