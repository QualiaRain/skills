# Wake-on-change watcher for threads you did NOT comment on

The second half of `gh-comment-watch`, moved here from SKILL.md. Use it when you want a Claude Code
session to notice new activity on one or more external PRs/issues (a maintainer reply, a review, a
label, a merge or close) and **wake itself to act**, without babysitting it and without a timer that
re-reads cold context every half hour for nothing.

The pattern works for **any external resource you can poll** (a CI run, a release feed, a status
page). GitHub is the worked example.

## Lead with the negative result (so nobody re-investigates it)

**A local Claude Code session cannot receive a true push event from GitHub.** The session runs behind
NAT with no inbound port; a GitHub "push" means a **webhook**, which needs a publicly reachable HTTP
receiver. The only real-push path is `webhook + a public tunnel (ngrok/cloudflared) + a local
listener`: **not worth it for a few threads**, and it opens an inbound attack surface. Do not build
it for routine PR-watching.

Verified empirically (the answers are stable; don't re-run them):

- **No GraphQL subscriptions.** `gh api graphql -f query='{__schema{subscriptionType{name}}}'` gives
  `subscriptionType: null`. GitHub's GraphQL API has no streaming/subscription type.
- **The Notifications REST API is poll-only**, with a server-enforced `X-Poll-Interval` **floor of 60s**.
- **`gh` has no `--watch` / event-stream subcommand.**
- **A GitHub MCP server doesn't change this**: it is request/response, not a push channel. (Claude
  Code can subscribe to events that an MCP server *offers*, an opt-in beta since v2.1.349, but only
  a server that pushes GitHub events would help, and the default GitHub servers are request/response.)

So for a local session every real option is **polling**.

### Hosted PR-watching features, and why they rarely fit an upstream thread

Claude Code has built-in PR watching on some surfaces. Check whether it fits before polling:

- **Auto-fix** (Claude Code on the web, `/autofix-pr` from a terminal, the mobile app, and the
  Desktop app's PR card) watches a PR and responds to CI failures and review comments. On the web
  it needs the Claude GitHub App installed on the repository, which is rarely true of an upstream
  repo you don't own, and it acts on its own (pushes fixes), so it does not respect this skill's
  post-only-on-the-owner's-go gate. Desktop's Auto-fix needs `gh` installed and signed in, and
  handles review comments only from people with push access or GitHub Apps.
- **Cloud scheduled tasks (routines)** can start on GitHub events, but they run on a fresh clone
  with no access to your local files.
- If your surface gives you a dedicated PR-activity subscription tool and the owner is happy with
  how it posts, use it instead of polling.

Sources: [Auto-fix pull requests](https://code.claude.com/docs/en/claude-code-on-the-web#auto-fix-pull-requests),
[Desktop: monitor pull request status](https://code.claude.com/docs/en/desktop#monitor-pull-request-status),
[Compare scheduling options](https://code.claude.com/docs/en/scheduled-tasks#compare-scheduling-options),
[changelog 2.1.349](https://code.claude.com/docs/en/changelog).

## The right answer: a hybrid (primary signal + long backstop)

A **primary background signal** plus a **long fallback**, instantiated for GitHub.

### 1. Primary signal: a `run_in_background` long-poll task

The load-bearing mechanism: when a `run_in_background` Bash task exits, Claude Code delivers the
result to Claude as a new turn, so the session wakes without a prompt. So write a script that:

- records each watched thread's baseline `updatedAt|state`,
- sleeps 60s in a loop and re-reads,
- `exit 0`s **the instant any thread differs** from its baseline.

That wakes the session about a minute after real activity, at **zero idle-wake cost** (a background
sleep costs nothing; only the exit-on-change wakes you).

Watch `updatedAt` + `state` **directly**: both bump on a comment, review, label, merge, or close. Do
not route this through the Notifications API: its per-thread subscription/read state is fiddly and
easy to get wrong, and `updatedAt|state` is a clean, total signal.

**Time limit.** In a local session you work in (terminal, desktop app, VS Code) background commands
have no time limit. In an unattended session (`claude -p`, the Agent SDK, CI, a cloud session) a
background command gets 30 minutes by default, or the `timeout` passed with `run_in_background`, up
to 2 hours (`BASH_MAX_TIMEOUT_MS` raises that); in a `-p` run whose prompt is passed as text the
default is 10 minutes. There, pass `timeout: 7200000` and relaunch on the notice
`Background command "..." was stopped after reaching its background time limit`.
Source: [Time limit for background commands](https://code.claude.com/docs/en/tools-reference#time-limit-for-background-commands).

### 2. Backstop: a long one-shot wake-up

Its **only** job is to catch a silently dead watcher: on fire, re-check the threads once and
**relaunch** the background task if it died. The backstop never drives the action (the background
task's exit does), so the two can't double-act.

- Usually a **one-shot scheduled task** (`CronCreate` with recurrence off, or just ask: "in 60
  minutes, check the watcher is alive"). It deletes itself after firing.
- Inside a **self-paced `/loop`**, use `ScheduleWakeup` instead: it picks the next iteration between
  one minute and one hour out (60 to 3600 seconds), and `stop: true` ends the loop.

Sources: [Set a one-time reminder](https://code.claude.com/docs/en/scheduled-tasks#set-a-one-time-reminder),
[tools reference: ScheduleWakeup](https://code.claude.com/docs/en/tools-reference).

## Why this matters: the win is COST, not latency

A naive 30-minute timer wakes the session **~48 times a day**, each time a full **cold context
re-read**, even when nothing happened. The background watcher wakes it **only on real activity**. On
a metered plan that is the entire benefit. (Latency improving from 30 minutes to about 1 is real but
usually irrelevant for a maintainer reply; don't sell the latency, sell the avoided idle wakes.)

## The hard limit: state it plainly so nobody chases a fix

**Session-scoped watching only runs while the Claude Code session is open.** Session open: hands-off,
it wakes on change. Session closed: the watch **stops**. `--resume` / `--continue` restore
`CronCreate` tasks that haven't expired, but **not** the background commands and monitors that were
running; start those again.

What can run with the session closed:

- A **Desktop scheduled task** runs on your machine with your local files and needs no open session
  (the machine must be on; the minimum interval is 1 minute when Claude sets it). It is a timer, so
  it pays the cold re-read on every fire, the cost the hybrid above avoids; use it only when the
  watch must survive the session.
- A **cloud scheduled task (routine)** runs with your machine off, but on a fresh clone with **no
  local files**. The follow-on work here (run a verifier, push a fix from a local clone, run local
  reproducers) needs your local files, so a routine can detect the change but not do the thing you
  wake up to do. Don't propose one as the fix.

Source: [Compare scheduling options](https://code.claude.com/docs/en/scheduled-tasks#compare-scheduling-options)
and [Limitations](https://code.claude.com/docs/en/scheduled-tasks#limitations).

## Copy-paste watcher template

Drop this in a gitignored scratch dir (e.g. `<project>/tmp/watch_threads.sh`), fill the PLACEHOLDERs,
strip CR, and launch it with `run_in_background: true`. It is deliberately rote so the cheapest model
can replay it with no reasoning.

```bash
#!/usr/bin/env bash
# Background long-poll watcher. Exits 0 the instant any watched thread changes
# (new comment/review/label/state), which re-invokes the Claude Code session via
# run_in_background's exit notification. Zero idle-wake cost; a long one-shot wake-up backstops it.
set -u
REPO="OWNER/REPO"          # e.g. OWNER/REPO

# One getter per watched thread. PR -> `gh pr view`, issue -> `gh issue view`.
# Add/remove getters to match the threads you're watching.
get_a() { gh pr    view PR_NUMBER    --repo "$REPO" --json updatedAt,state -q '.updatedAt+"|"+.state' 2>/dev/null; }
get_b() { gh issue view ISSUE_NUMBER --repo "$REPO" --json updatedAt,state -q '.updatedAt+"|"+.state' 2>/dev/null; }

base_a="$(get_a)"; base_b="$(get_b)"
echo "baseline  a=$base_a  b=$base_b"

fail_a=0; fail_b=0         # failed reads in a row

# 2880 cycles * 60s = 48h safety bound; on timeout it exits and the session re-checks + relaunches.
max_cycles=2880
for ((i=0; i<max_cycles; i++)); do
  sleep 60
  cur_a="$(get_a)"; cur_b="$(get_b)"
  # An empty result is a failed read (network/auth blip): not a change, and no reason to skip the other
  # thread. If the baseline read failed, the first good read is the baseline.
  if [ -n "$cur_a" ]; then fail_a=0; base_a="${base_a:-$cur_a}"; else fail_a=$((fail_a+1)); fi
  if [ -n "$cur_b" ]; then fail_b=0; base_b="${base_b:-$cur_b}"; else fail_b=$((fail_b+1)); fi
  if [ "${cur_a:-$base_a}" != "$base_a" ] || [ "${cur_b:-$base_b}" != "$base_b" ]; then
    echo "CHANGE DETECTED at cycle $i"
    echo "a: $base_a  ->  ${cur_a:-(read failed)}"
    echo "b: $base_b  ->  ${cur_b:-(read failed)}"
    exit 0
  fi
  if [ "$fail_a" -ge 10 ] || [ "$fail_b" -ge 10 ]; then
    echo "READ FAILING (reads in a row that failed: a=$fail_a b=$fail_b). Check the number, the repo and gh auth,"
    echo "read the threads once (a change may have been missed), then relaunch."
    exit 0
  fi
done
echo "max cycles reached (48h), no change detected"
exit 0
```

**Launch sequence:**

1. **Strip CR first** (Windows/Git-Bash: a stray `\r` breaks the shebang and the loop):
   `sed -i 's/\r$//' "<project>/tmp/watch_threads.sh"`
2. **Run it** with the Bash tool, `run_in_background: true` (in an unattended or cloud session also
   `timeout: 7200000`). On exit you're re-invoked; read its stdout to see which thread changed (or
   can't be read), then act. Posting, and running anything a comment supplies, still follow the
   autonomy boundary in SKILL.md.
3. **Arm the backstop**: a one-shot wake-up about an hour out whose only job, on fire, is to confirm
   the background task is alive and relaunch it if not.

### Gotchas baked into the template (don't re-derive these)

- **Windows CR.** Strip `\r` before running, every time; silent breakage otherwise.
- **gh JSON read.** `gh pr view <N> --repo <owner/repo> --json updatedAt,state -q '.updatedAt+"|"+.state'`
  (and `gh issue view` identically). `updatedAt|state` is the total change signal.
- **Tolerate empty results, per thread.** A network/auth blip returns an empty string: never a
  "change", at the baseline read either, and never a reason to skip the other threads. Ten in a row
  on one thread end the watch with `READ FAILING`.
- **Max-cycle safety bound.** The loop exits by itself after about 48h (`exit 0`), so a forgotten
  watcher becomes a re-check, not an immortal process; the backstop relaunches if the threads still
  matter. In an unattended session the background time limit (2 hours at most by default) ends it
  sooner; relaunch on that notice.
