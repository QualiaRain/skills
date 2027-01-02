# `watch_issue.sh` in detail

What the watcher in `scripts/watch_issue.sh` does, for when SKILL.md's summary is not enough:
debugging a quiet watch, resetting one, or changing the script. The script's header comment is the
authority; this file restates it in prose.

## Environment

| Variable | Required | Meaning |
|---|---|---|
| `GCW_REPO` | yes | `owner/repo`. For a fork PR this is the **upstream** repo, because the PR object lives upstream. Pointing it at your fork watches nothing. |
| `GCW_NUMBER` | yes | Issue or PR number. |
| `GCW_ME` | no | Account whose own items are ignored (matched case-insensitively). Default: `gh api user --jq .login`. |
| `GCW_DIR` | no | Directory for the state files. Default: `$TMPDIR`, else `/tmp`. Set it to a writable, gitignored scratch dir so the state survives a restart and is never committed. On Windows/Git-Bash use a forward-slash absolute path. |
| `GCW_INTERVAL` | no | Seconds between polls. Default 60; keep it at 30 or more for a remote API. |

A missing `GCW_REPO` or `GCW_NUMBER` makes bash exit at once with a `set GCW_REPO=...` message.

## Output lines

Every line is one Monitor event. Bodies are flattened to one line and cut at 300 characters.

```
NEW COMMENT on OWNER/REPO#123 by alice (id 111): <body>
NEW REVIEW COMMENT on OWNER/REPO#123 by bob (id 222): src/x.py:42 <body>
NEW REVIEW on OWNER/REPO#123 by bob (id 333): [CHANGES_REQUESTED] <body>
STATE changed on OWNER/REPO#123: open -> closed
NOTE on OWNER/REPO#123: the last watch kept no record of what it had read, ...
```

- `STATE` values are GitHub's `open` / `closed`. **A merge shows as `open -> closed`**; check
  `gh pr view 123 --repo OWNER/REPO --json state` (`MERGED` vs `CLOSED`) before you call it merged.
  A reopen shows as `closed -> open`.
- Reviews are reported when they have a body or are `APPROVED`, `CHANGES_REQUESTED` or `DISMISSED`.
  The empty `COMMENTED` review GitHub creates to hold inline notes is skipped, so a batch of line
  comments is not counted twice.
- For a plain issue only `NEW COMMENT` and `STATE` lines appear (the `pulls/*` endpoints don't exist).
  Whether the number is a PR is read again with the state on every poll, so one failed call cannot
  leave the reviews unwatched for the rest of the run.

## Channels and dedup

| Channel | Endpoint | Seen-file key |
|---|---|---|
| conversation comments | `issues/{n}/comments` | `<id>` (bare) |
| inline review comments | `pulls/{n}/comments` | `rc:<id>` |
| review submissions | `pulls/{n}/reviews` | `rv:<id>` |

Every page of each list is read (no 100-item cap). Dedup is by key in the seen-file, so an edited
comment or a re-fetch never fires twice. The two PR channels are prefixed because their id spaces
are separate.

## Baseline

- The **first successful read of each channel** records every item already there as seen and
  reports nothing, so an old discussion is not replayed as NEW. On a thread with history, no output
  after launch is correct.
- The channel names that have been baselined go in `gcw-<slug>.base`, written only after a read
  succeeds. A launch that fails before any read works baselines again next time, and one failing
  channel never silences new items on the channels that work.
- The first state read is the state baseline (not reported). After that, the last line of
  `gcw-<slug>.state` is the last known state, so a close, merge or reopen that happened while no watch
  was running is reported by the next launch. The file is re-read before each poll, so a change that
  another watcher on the same thread already reported is not reported again.

## State files

In `GCW_DIR`, with `<slug>` = `OWNER_REPO-<number>`:

| File | Meaning |
|---|---|
| `gcw-<slug>.seen` | Keys already handled: the baseline plus everything reported since. |
| `gcw-<slug>.base` | Channels whose baseline has been taken. Only valid together with the seen-file. |
| `gcw-<slug>.state` | `open` / `closed`, one per line; the last line is the last known state. Appended, never rewritten, so being killed mid-write can't hide the next change. |
| `gcw-<slug>.alive` | Heartbeat, touched **only after a poll where every call worked**. Missing or stale means dead *or* failing every poll. |
| `gcw-<slug>.err` | `gh api` errors and `poll failed:` / `stopped:` lines, each with a UTC timestamp. |
| `gcw-<slug>.baselined` | Left by an older version of the script. Taken over once (all three channels count as baselined) and then deleted. |

Each launch starts afresh: it deletes `.alive` and empties `.err`.

**To start over** (report nothing old, re-baseline everything): delete the seen-file, even while a
watch is running. Without a seen-file the script throws away `.base`, `.state` and any
`.baselined` as stale; a running watch notices on its next read and takes the baselines again.

**A seen-file with no `.base`** comes from the first version of the script or a half-finished
baseline. The script cannot tell which, so it baselines again and prints the `NOTE ...` line once:
read the thread yourself, since anything that arrived in between will not be reported.

## Exit behaviour

The script normally runs until Monitor's deadline ends it. It exits by itself, with status 1, only:

- **No account to exclude.** `GCW_ME` is unset and `gh api user` failed three times (after waits of
  0, 15 and 30 seconds; the error is in `.err`). It refuses to run with an empty exclusion, which
  would make your own replies look like new comments. Fix `gh auth` or set `GCW_ME`.
- **A setting it cannot use.** `GCW_DIR` cannot be created or written to, a state file in it is a
  link, not a regular file or (in a shared folder) not yours, or `sleep` rejects `GCW_INTERVAL`. The
  message on stderr says which.
- **An event could not be printed or recorded.** Nobody is reading any more (Claude Code is gone) or
  the disk is full. The event is left unrecorded, so the next launch reports it; `.err` gets a
  `stopped: an event could not be printed or recorded` line.

A failed poll does **not** end the watch: it is logged in `.err`, the heartbeat is not touched, and
the next poll tries again.

## Delivery pacing

An event is recorded as seen only after it was printed. Reported events are printed 3 seconds apart,
because (observed in December 2026, not documented) Monitor joins what is printed within 200 ms into one message, cuts that at 3,000
characters, and drops messages that keep coming faster than one per 2 seconds. A review with 20
inline comments therefore takes about a minute to arrive. Baseline items are recorded without the
pause.

## Rate limit

The authenticated GitHub limit is 5,000 requests an hour. A poll costs 2 calls for an issue and 4
for a PR (one state call plus one per channel), one more when a repo with Issues turned off refuses
the state call and the `pulls/` fallback is used, and more only on a channel with over 100 items,
since every page is read. At 60 seconds that is well under the limit.
