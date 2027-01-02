#!/usr/bin/env bash
# Event-driven watcher for a GitHub issue/PR thread.
#
# Emits ONE stdout line per NEW item from anyone other than the authenticated
# account, across THREE channels for a PR:
#   - conversation comments   (issues/{n}/comments)   seen-key: <id>     (bare)
#   - inline review comments  (pulls/{n}/comments)     seen-key: rc:<id>
#   - review submissions      (pulls/{n}/reviews)      seen-key: rv:<id>
# plus issue/PR state changes. For a plain ISSUE only the conversation channel
# and state are polled (the pulls/* endpoints don't exist). Which of the two it is
# comes with the state on every poll, so one failed call can't leave the reviews
# unwatched for the rest of the run.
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
# down, and a close, merge or reopen too (the last line of gcw-<slug>.state is the
# last known state). Conversation-comment keys are bare; the two PR channels are
# prefixed so their separate id-spaces can never collide.
#
# Delivery: an event is recorded only after it was printed. If printing fails,
# nobody is reading any more (Claude Code is gone), so the script stops and the
# next launch reports the event. Events are printed 3 seconds apart, because
# Monitor cuts and drops output that comes faster.
#
# Loop-safety: the authenticated account's OWN items are excluded, so a reply you
# post never re-triggers the watch. If that account cannot be resolved the
# script exits instead of watching with nothing excluded.
#
# Health: every list is read to its last page. Errors are appended to gcw-<slug>.err and
# the gcw-<slug>.alive heartbeat is touched ONLY after a fully successful poll,
# so a stale heartbeat means "failing", not "quiet". Both start afresh at each launch.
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
STATE="$DIR/gcw-$slug.state"
OLD="$DIR/gcw-$slug.baselined"   # the previous version's record that its baseline was taken
# In a shared /tmp, another user can put these there first. Writing to a link would go to the file it points to, a pipe
# would hang the script, and a ready-made seen-file would hide the comments it lists.
for f in "$SEEN" "$ALIVE" "$ERR" "$BASE" "$STATE" "$OLD"; do
  if [ -L "$f" ] || { [ -e "$f" ] && { [ ! -f "$f" ] || { [ -k "$DIR" ] && [ ! -O "$f" ]; }; }; }; then
    echo "gh-comment-watch: $f is a link, not a regular file or not yours. Delete it, or set GCW_DIR to a folder of your own." >&2
    exit 1
  fi
done
rm -f "$ALIVE"
# Without this file every gh call below would fail before gh even starts, and the watch would only look quiet.
if ! { : > "$ERR"; } 2>/dev/null; then
  echo "gh-comment-watch: cannot write in $DIR. Set GCW_DIR to a folder that can be written to." >&2
  exit 1
fi
trap '' PIPE   # let a print that nobody can read fail instead of killing the script, so stop() can handle it
# When a call fails, gh prints the error message where the answer would be, so only the exit status can be
# trusted. (Taken for a login, that message would leave your own comments counted as new.) Try three times,
# because one failed call should not end a watch that is launched again every half hour.
ME="${GCW_ME:-}"
for wait in 0 15 30; do
  if [ -z "$ME" ]; then sleep "$wait"; ME="$(gh api user --jq .login 2>>"$ERR")" || ME=""; fi
done
ME="${ME//[$'\r\n ']/}"
if [ -z "$ME" ]; then
  echo "gh-comment-watch: cannot resolve the account to exclude (gh api user failed; see $ERR). Set GCW_ME or fix gh auth." >&2
  exit 1
fi
export ME
# A baseline record only describes the seen-file it was written with. Without a seen-file (first
# launch, or a reset) any record left over is stale: trusting it would replay the whole thread as NEW.
[ -f "$SEEN" ] || rm -f "$BASE" "$OLD" "$STATE"
# Take over the old record once, then remove it so that it can't undo a later reset.
if [ -f "$OLD" ]; then
  [ -f "$BASE" ] || printf 'conv\nrc\nrv\n' > "$BASE"
  rm -f "$OLD"
fi
# A seen-file with no record at all is from the first version of this script, or a half-finished baseline.
# There is no telling which, so it is baselined again, and what that may skip is said once.
if [ -f "$SEEN" ] && [ ! -f "$BASE" ]; then
  printf 'NOTE on %s#%s: the last watch kept no record of what it had read, so anything it missed will not be reported. Read the thread once.\n' "$GCW_REPO" "$GCW_NUMBER" || exit 1
fi
touch "$SEEN" "$BASE"

is_pr=""   # empty = not known yet

# Read the state, and whether this is a PR, in one call: sets cur and is_pr. Anything but a real answer
# leaves is_pr alone, because taking a failed call for "not a PR" would leave the reviews unwatched.
read_thread(){
  local out
  # The second call is a fallback, in case a repo with Issues turned off refuses the first.
  out="$(gh api "repos/$GCW_REPO/issues/$GCW_NUMBER" --jq '"\(.state) \(if .pull_request then "pr" else "issue" end)"' 2>>"$ERR")" ||
    out="$(gh api "repos/$GCW_REPO/pulls/$GCW_NUMBER" --jq '"\(.state) pr"' 2>>"$ERR")" || out=""
  out="${out//$'\r'/}"
  cur="${out% *}"
  case "$out" in
    "open pr"|"closed pr") is_pr=1;;
    "open issue"|"closed issue") is_pr=0;;
    *) cur=""; printf '%s poll failed: state of %s#%s\n' "$(date -u +%FT%TZ)" "$GCW_REPO" "$GCW_NUMBER" >> "$ERR"; return 1;;
  esac
}

# An event could not be printed (or recorded). Leave it for the next launch instead of losing it.
stop(){
  printf '%s stopped: an event could not be printed or recorded; is anyone still reading?\n' "$(date -u +%FT%TZ)" >> "$ERR"
  exit 1
}

# Dedup a stream of "id<TAB>author<TAB>body" lines and emit the new ones.
#   $1 = seen-key prefix ("" = bare), $2 = human label, $3 = channel name
# Until the channel is baselined, new keys are recorded silently. Fails at the first
# item it can't print or record, and leaves that one unrecorded.
emit_new(){
  local pfx="$1" label="$2" chan="$3" id author body key known quiet=0
  grep -qxF "$chan" "$BASE" 2>/dev/null || quiet=1
  # Old items are checked against a copy, because starting grep for each of them on every poll is slow.
  known=$'\n'"$(cat "$SEEN" 2>/dev/null)"$'\n'
  while IFS=$'\t' read -r id author body; do
    id="${id//[$'\r\n ']/}"
    [ -z "$id" ] && continue
    key="$pfx$id"
    case "$known" in *$'\n'"$key"$'\n'*) continue;; esac
    if ! grep -qxF "$key" "$SEEN" 2>/dev/null; then
      if [ "$quiet" = 0 ]; then
        printf 'NEW %s on %s#%s by %s (id %s): %s\n' "$label" "$GCW_REPO" "$GCW_NUMBER" "$author" "$id" "$body" || return 1
      fi
      printf '%s\n' "$key" >> "$SEEN" || return 1
      # Monitor joins what is printed within 200 ms into one message and cuts that at 3000 characters. It also
      # drops messages that keep coming faster than one per 2 seconds. Without a pause, most of a long review
      # would be lost.
      if [ "$quiet" = 0 ]; then sleep 3; fi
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
  if [ -n "$out" ]; then printf '%s\n' "$out" | emit_new "$pfx" "$label" "$chan" || stop; fi
  grep -qxF "$chan" "$BASE" 2>/dev/null || printf '%s\n' "$chan" >> "$BASE" || stop
  return 0
}

while true; do
  ok=1
  # From the file every time, because another watcher may have reported a change. And before asking GitHub,
  # because an answer older than that report would look like a change back.
  state="$(tail -n 1 "$STATE" 2>/dev/null)"   # empty = not known yet: then the answer is the baseline
  read_thread || ok=0

  # 1) Conversation comments (issue + PR conversation tab). Keys stay bare.
  poll "repos/$GCW_REPO/issues/$GCW_NUMBER/comments?per_page=100" \
    '.[] | select((.user.login // "" | ascii_downcase) != (env.ME | ascii_downcase)) | "\(.id)\t\(.user.login)\t\((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
    "" "COMMENT" conv || ok=0

  if [ "$is_pr" = 1 ]; then
    # 2) Inline review comments (line notes in the "Files changed" tab). Prefix rc:
    poll "repos/$GCW_REPO/pulls/$GCW_NUMBER/comments?per_page=100" \
      '.[] | select((.user.login // "" | ascii_downcase) != (env.ME | ascii_downcase)) | "\(.id)\t\(.user.login)\t\((.path // "?") | gsub("[\n\r]+"; " ")):\(.line // .original_line // 0) \((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
      "rc:" "REVIEW COMMENT" rc || ok=0

    # 3) Review submissions (APPROVED / CHANGES_REQUESTED / a review summary body).
    #    Skip the empty "COMMENTED" wrapper GitHub auto-creates to hold inline notes.
    poll "repos/$GCW_REPO/pulls/$GCW_NUMBER/reviews?per_page=100" \
      '.[] | select((.user.login // "" | ascii_downcase) != (env.ME | ascii_downcase)) | select(((.body // "") | length > 0) or (.state == "APPROVED") or (.state == "CHANGES_REQUESTED") or (.state == "DISMISSED")) | "\(.id)\t\(.user.login)\t[\(.state)] \((.body // "") | gsub("[\n\r]+"; " ") | .[0:300])"' \
      "rv:" "REVIEW" rv || ok=0
  fi

  # 4) State flip (closed / merged / reopened), including one that happened while this was not running.
  if [ -n "$cur" ] && [ "$cur" != "$state" ]; then
    if [ -n "$state" ]; then
      printf 'STATE changed on %s#%s: %s -> %s\n' "$GCW_REPO" "$GCW_NUMBER" "$state" "$cur" || stop
    fi
    # Added at the end, not written over: being killed right here must not leave an empty file, which would
    # hide the next change.
    printf '%s\n' "$cur" >> "$STATE" || stop
  fi

  # Heartbeat only after a fully successful poll (mtime checked by the backstop).
  [ "$ok" = 1 ] && : > "$ALIVE"

  # Going on after a failed sleep would poll GitHub without any pause.
  if ! sleep "$INT"; then
    echo "gh-comment-watch: cannot wait '$INT' seconds. Set GCW_INTERVAL to a whole number." | tee -a "$ERR" >&2
    exit 1
  fi
done
