---
name: gh-comment-watch
description: "After posting a Claude-authored comment to an external or upstream GitHub issue or PR, arm an event-driven watch that fires on a reply or state change, then analyze, re-test and draft follow-ups (posted on the owner's go) until resolved. Also for watching a thread you did NOT comment on - monitor this PR for replies, ping me when the maintainer responds, notify me when #NNNN changes. Not for comments in the owner's own voice."
---

# Post-comment watch: arm an event-driven monitor, follow up until done

When you post a Claude-authored comment to an upstream GitHub issue/PR, **posting is only half the
job** — a maintainer or reporter will often reply, and an AI being slow to answer follow-ups on its
own comment is the failure this skill prevents. So immediately after posting, **arm an event-driven
watch** that wakes you the moment there's a reply, then analyze and draft the follow-up right away.

## When this fires

- **TRIGGERS:** any comment you (Claude) post to a GitHub issue/PR the account owner does **not**
  own — the disclosed, Claude-authored kind that can draw a follow-up.
- **SKIPS:** a comment drafted in the account owner's own voice that they review and send; a terminal
  sign-off that expects no reply ("thanks, confirmed fixed"); non-GitHub messages (Slack/email);
  PR branch-push/open mechanics (that's `upstream-submission-walkthrough`, in this pack).

## The autonomy boundary

A public reply posts under the owner's GitHub account, so **by default nothing is posted without the
owner's explicit go.** Drafting is automatic; posting is gated. On a watched-thread event:

- **On-topic follow-up to the comment** (the bug, the workaround, the fix, a clarifying question you
  can answer) → analyze, re-test locally if it needs evidence, **draft the reply** (say it was
  AI-assisted when the project expects that — check CONTRIBUTING or how earlier comments did it),
  then **show the draft to the owner and post only on their go**, via `gh-safe-comment-edit`.
- **Opt-in auto-posting.** If the owner explicitly says to auto-post routine follow-ups on *this*
  thread (e.g. "you can answer their questions on #123 without asking"), post on-topic replies
  without waiting, and report each one after posting. The opt-in is per thread and ends when the
  watch stops; never assume it carries over to another thread or session.
- **A new outward ACTION beyond replying** — the maintainer wants a PR opened (especially in a
  *different* repo), or wants a code change on the upstream project's side → **SURFACE the bigger
  action to the owner** with a ready plan (and a draft ack if one is natural). Do not auto-open,
  even with auto-posting on.
- **Contentious / a disagreement with the maintainer / anything reputational** → **SURFACE, never
  auto-post**, even with auto-posting on.
- **No activity** → stay silent; the monitor keeps watching.

## Procedure

### 1. Post the comment
Use `gh-safe-comment-edit` (`ghsafe.py post`) — never hand-roll a `gh api` write (mojibake/CRLF
risk). If the project expects AI-assisted comments to say so, make sure the content does before
posting. Capture the numeric comment id (printed by
`ghsafe.py post`) and the issue/PR number.

### 2. Arm the event-driven monitor
The watcher script is `scripts/watch_issue.sh` (in this skill). It polls every 60s and emits one
line per NEW comment (anyone but the authenticated account) or state change, dedup'd by comment id.

- **First launch records a baseline.** Every comment and review that already exists when the watch
  starts is written to the seen-file and **not** reported, and the current state is noted. Only
  activity after launch is NEW — so arming a watch on a long-running thread does not dump its history
  on you as if it were fresh. The baseline is taken per channel (comments, review comments, reviews)
  on that channel's first *successful* read, so a launch that fails before any read works baselines
  again next time, and one failing channel does not swallow new items on the others.
- **Later launches pick up where the last one stopped.** They report every comment and review since
  then, and whether the thread was closed or reopened. That includes what a watch left running after a
  crash found while nobody was reading.
- **All pages are read** (no 100-item cap), so busy threads are covered.
- **Events come 3 seconds apart**, because Monitor cuts long messages and drops ones that come too
  fast. A review with 20 inline comments takes a minute to arrive.
- **It refuses to start without an account to exclude.** If `gh api user` fails three times (not
  logged in, network down) and `GCW_ME` isn't set, it exits with an error instead of running with an
  empty exclusion — which would make your own replies look like new comments.

Smoke-test the two calls it depends on, then launch it under the `Monitor` tool:

```
# Smoke-test: both must print a value with no error (your login; a comment count).
gh api user --jq .login
gh api --paginate "repos/OWNER/REPO/issues/123/comments" --jq length

# Launch under Monitor (timeout_ms=1800000; before Claude Code 2.1.271 also persistent=true), description e.g.
#   "new comments / state changes on OWNER/REPO#123":
GCW_REPO=OWNER/REPO GCW_NUMBER=123 GCW_DIR=<project>/tmp \
  bash "<this-skill>/scripts/watch_issue.sh"
```

**Launch it again each time it ends.** Since Claude Code 2.1.271, Monitor ends every watch after at
most 30 minutes, even with `persistent=true`, and gives you one notice when it does. Run the same
command again on that notice, until the thread is resolved (step 5). If the watch stopped with an
error instead, read `gcw-<slug>.err` first. An expired login needs the owner; after a network or
server error, wait a minute and launch again.

**After updating this skill**, stop any `watch_issue.sh` still running from before: older versions
mark replies as seen even when nobody is reading them.

After launch, on a thread that already has discussion, **no output is correct** — the existing
items went into the baseline. Within ~60s `gcw-<slug>.alive` should exist and `gcw-<slug>.err`
should be empty or absent; if not, read the `.err` file.

Set `GCW_DIR` to a writable, gitignored scratch dir (so the state files persist across a restart but
never get committed). On Windows/Git-Bash use forward-slash absolute paths.

**State files** in `GCW_DIR` (`<slug>` = `OWNER_REPO-<number>`):
- `gcw-<slug>.seen` — ids already handled (the baseline plus everything reported since).
- `gcw-<slug>.base` — the channels whose baseline has been taken. It only counts together with the
  seen-file: to start over, delete the seen-file (even while the watch is running).
- `gcw-<slug>.state` — open or closed; the last line is the last known state, so that a change while the
  watch was off is still reported.
- `gcw-<slug>.alive` — heartbeat, touched **only after a successful poll**. A missing or stale
  heartbeat therefore means the watch is dead *or* failing every poll — either way, look.
- `gcw-<slug>.err` — `gh api` errors (auth expired, rate limit, network). Read it whenever the
  heartbeat is stale or the watch has been suspiciously quiet. Each launch starts both files afresh.

`Monitor`, `ScheduleWakeup` and `TaskStop` are Claude Code tools; which ones you have depends on your
version and surface. If `Monitor` is missing, use the `run_in_background` pattern in "Watching a
thread you did NOT just comment on" below.

### 3. Arm a liveness backstop (optional but recommended)
A long `ScheduleWakeup` (~30 min) whose ONLY job is to relaunch the monitor if it died — it checks
the heartbeat file `GCW_DIR/gcw-<slug>.alive` (touched after each successful poll, ~60s):
`find "<GCW_DIR>/gcw-<slug>.alive" -mmin -5` → prints path = healthy (re-arm, silent); prints
nothing = dead or failing → read `gcw-<slug>.err`; if it shows an auth error, tell the owner
(relaunching won't fix an expired login); otherwise relaunch the Monitor and re-arm. The
backstop **never polls or posts** — replies are driven only by the monitor's emitted events
(prevents double-posting). Because the state files persist, a relaunched monitor does not re-baseline:
it still reports anything that happened during the downtime, a close or merge included.

### 4. Handle each emitted event
When a `NEW …` or `STATE changed …` event lands, act per the autonomy boundary above. Several events
can belong together, like a review and its inline comments, and each shows only the first 300
characters. So read the thread itself before you draft, also when a `NOTE …` asks for it or Monitor
says it cut or dropped output. Record
what you drafted and posted in the project's notes/handoff file (e.g. `next.md`), if it has one. An
event does not end the watch: relaunch it only when Monitor says that it ended.

### 5. Stop when resolved
"Resolved" = the issue/PR is **closed or merged**, OR the maintainer/reporter **confirms and nothing
is pending**, OR the thread has been **quiet for ~7 days** after the last exchange, OR the account
owner says stop. Then `TaskStop` the monitor and omit the backstop re-arm. Until then, keep watching.

## Loop-safety invariants (do not break)

- **Exclude the authenticated account** (`GCW_ME`, default `gh api user --jq .login`; the script
  exits if neither resolves) — a posted reply must never re-trigger the watch.
- **Dedup by comment id** via the persistent seen-file — an edit or a re-fetch must not re-handle a
  comment (which would double-reply).
- **Backstop never posts** — only the monitor's events drive replies.
- **Session-bound** — Monitor and ScheduleWakeup both die when the session ends. To keep watching
  across sessions, the project's `next.md`/handoff must say how to re-arm (relaunch the Monitor with
  the same env + command); leave a watch entry there.
- **Posting mechanics are delegated** — posting goes through `gh-safe-comment-edit`. This skill owns
  only the watch + the autonomy routing.

## Watching a thread you did NOT just comment on

You want a Claude Code session to notice when an external PR/issue gets new activity (a maintainer
reply, a review, a label, a merge/close) and **wake itself to act** — without you babysitting it and
without a usage-burning timer that re-reads cold context every half hour for nothing.

The pattern generalizes to **any external resource you can poll** (a CI run, a release feed, a status
page). GitHub is the worked example.

### Lead with the negative result (so nobody re-investigates it)

**A local Claude Code session CANNOT receive a true push event from GitHub.** The session runs behind
NAT with no inbound port; a GitHub "push" means a **webhook**, which needs a publicly reachable HTTP
receiver. The only real-push path is `webhook + a public tunnel (ngrok/cloudflared) + a local
listener` — **not worth it for a few threads**, and it opens an inbound attack surface. Do not build
it for routine PR-watching.

Verified empirically (don't re-run these — the answers are stable):

- **No GraphQL subscriptions.** `gh api graphql -f query='{__schema{subscriptionType{name}}}'` →
  `subscriptionType: null`. GitHub's GraphQL API has no streaming/subscription type.
- **Notifications REST API is poll-only**, with a server-enforced `X-Poll-Interval` **floor of 60s**.
- **`gh` has no `--watch` / event-stream subcommand.**
- **A GitHub MCP server, if you have one, doesn't change this** — it's request/response, not a push
  channel.

So for a local session every real option is **polling**. (Exception: some hosted surfaces, e.g.
Claude Code on the web, offer a PR-activity subscription tool. If you have one, use it instead.) The skill below is the cheapest correct way to poll.

### The right answer: a hybrid (primary signal + long backstop)

This is the `ScheduleWakeup` spec's own prescribed shape — a **primary background signal** plus a
**long fallback** — instantiated for GitHub.

#### 1. Primary signal — a `run_in_background` long-poll task

The load-bearing mechanism: a `run_in_background` Bash task **re-invokes the session when it exits**
(confirmed in the Bash tool spec). So write a script that:

- records each watched thread's baseline `updatedAt|state`,
- sleeps 60s in a loop and re-reads,
- `exit 0`s **the instant any thread differs** from its baseline.

That wakes the session ~1 minute after real activity, at **zero idle-wake cost** (a background sleep
costs nothing; only the exit-on-change wakes you).

Watch `updatedAt` + `state` **directly** — both bump on a comment, review, label, merge, or close. Do
NOT route this through the Notifications API: its per-thread subscription/read state is fiddly and
easy to get wrong, and `updatedAt|state` is a clean, total signal.

#### 2. Backstop — a long `ScheduleWakeup`

Arm one `ScheduleWakeup`, clamped to `[60, 3600]` seconds (max 1h). Its **only** job is to catch a
silently-dead watcher: on fire, re-check the threads once and **relaunch** the background task if it
died. The backstop never drives the action — the background task's exit does — so the two can't
double-act.

### Why this matters: the win is COST, not latency

A naive 30-minute timer wakes the session **~48×/day**, each time a full **cold context re-read**,
even when nothing happened. The background watcher wakes it **only on real activity**. On a metered
plan that is the entire benefit. (Latency improving from 30 min to ~1 min is real but usually
irrelevant for watching a maintainer reply — don't sell the latency; sell the avoided idle wakes.)

### The hard limit — state it plainly so nobody chases a fix

**This only runs while the Claude Code app/session is open.** App open → hands-off, it wakes on
change. App closed → the watch **pauses**, and resumes when you reopen. No mechanism fixes that
without cloud infrastructure.

And a cloud cron **cannot** substitute: the follow-on work — run a verifier, push a fix from a
**local** clone, run local reproducers — needs **your local files**. A cloud routine could
detect the change but couldn't do the thing you actually wake up to do. Don't propose one as the fix.

### Copy-paste watcher template

Drop this in a gitignored scratch dir (e.g. `<project>/tmp/watch_threads.sh`), fill the PLACEHOLDERs,
strip CR, and launch it with `run_in_background: true`. It is deliberately rote so the cheapest model
can replay it with no reasoning.

```bash
#!/usr/bin/env bash
# Background long-poll watcher. Exits 0 the instant any watched thread changes
# (new comment/review/label/state), which re-invokes the Claude Code session via
# run_in_background's exit notification. Zero idle-wake cost; a long ScheduleWakeup backstops it.
set -u
REPO="OWNER/REPO"          # e.g. OWNER/REPO

# One getter per watched thread. PR -> `gh pr view`, issue -> `gh issue view`.
# Add/remove getters to match the threads you're watching.
get_a() { gh pr    view PR_NUMBER    --repo "$REPO" --json updatedAt,state -q '.updatedAt+"|"+.state' 2>/dev/null; }
get_b() { gh issue view ISSUE_NUMBER --repo "$REPO" --json updatedAt,state -q '.updatedAt+"|"+.state' 2>/dev/null; }

base_a="$(get_a)"; base_b="$(get_b)"
echo "baseline  a=$base_a  b=$base_b"

# 2880 cycles * 60s = 48h safety bound; on timeout it exits and the session re-checks + relaunches.
max_cycles=2880
for ((i=0; i<max_cycles; i++)); do
  sleep 60
  cur_a="$(get_a)"; cur_b="$(get_b)"
  # Tolerate a transient empty result (network/auth blip) WITHOUT a false trigger.
  [ -z "$cur_a" ] && continue
  [ -z "$cur_b" ] && continue
  if [ "$cur_a" != "$base_a" ] || [ "$cur_b" != "$base_b" ]; then
    echo "CHANGE DETECTED at cycle $i"
    echo "a: $base_a  ->  $cur_a"
    echo "b: $base_b  ->  $cur_b"
    exit 0
  fi
done
echo "max cycles reached (48h), no change detected"
exit 0
```

**Launch sequence:**

1. **Strip CR first** (Windows/Git-Bash — a stray `\r` breaks the shebang and the loop):
   `sed -i 's/\r$//' <project>/tmp/watch_threads.sh`
2. **Run it** with the Bash tool, `run_in_background: true`. On exit you're re-invoked; read its
   stdout to see which thread changed, then act.
3. **Arm the backstop** — a `ScheduleWakeup` of ~3600s whose only job, on fire, is to confirm the
   background task is alive and relaunch it if not.

#### Gotchas baked into the template (don't re-derive these)

- **Windows CR.** Strip `\r` before running, every time — silent breakage otherwise.
- **gh JSON read.** `gh pr view <N> --repo <owner/repo> --json updatedAt,state -q '.updatedAt+"|"+.state'`
  (and `gh issue view` identically). `updatedAt|state` is the total change signal.
- **Tolerate empty results.** A network/auth blip returns an empty string; `continue` past it so it
  never counts as a "change" and fires a false wake.
- **Max-cycle safety bound.** The loop self-exits after ~48h (`exit 0`) so a forgotten watcher
  becomes a re-check, not an immortal process; the backstop relaunches if the threads still matter.

### Which half of this skill to use

- **You just posted a comment and want to handle the replies** → the first half (`watch_issue.sh`
  under `Monitor`, plus the autonomy boundary). It emits each new comment/review as an event.
- **You just want to be woken when a thread changes** (no reply policy, maybe several threads) →
  this template. It exits once on any change and leaves the next move to you.
- **`loop-engineering`** (in this pack) is the inward-facing sibling: iterate-until-green on
  **your own** work toward a measurable finish. This section watches an **external** resource you
  don't control. Cross-link, don't duplicate.

## Notes / limits

- **All three PR feedback channels are watched** (verified against a real PR):
  conversation comments (`issues/{n}/comments`), inline review comments in the Files-changed tab
  (`pulls/{n}/comments`, emitted with `file:line`), and review submissions
  (`pulls/{n}/reviews`, emitted with `[APPROVED]`/`[CHANGES_REQUESTED]`/etc.). The empty `COMMENTED`
  review wrapper GitHub auto-creates to hold inline notes is filtered out so it isn't double-counted.
  For a plain issue the pulls/* channels are skipped.
- **`GCW_REPO` is the UPSTREAM repo for a fork PR.** A fork→upstream PR object lives on the upstream
  repo, so point the watch at e.g. `OWNER/REPO`, never `yourfork/REPO`, or it watches nothing.
- Authenticated GitHub rate limit is 5000/hr; 60s polling (~4 calls/cycle for a PR, more only on
  threads with over 100 items per channel, since every page is read) is well under it.
- The project's own rules (CLAUDE.md, CONTRIBUTING) still bind every action the watch takes —
  re-tests stay local, and anything the project forbids stays forbidden while watching.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
