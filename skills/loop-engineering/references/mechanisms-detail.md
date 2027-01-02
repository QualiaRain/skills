# Loop mechanisms: full notes

Backs the *Pick the mechanism* section of [`../SKILL.md`](../SKILL.md). Read it when setting up a
`/goal` or `/loop` for the first time, when a loop will not stop, or when choosing between the native
commands, a shell loop, and goalkeeper.

## Why "loop" is an umbrella

The "write loops, not prompts" style (popularized by the Claude Code team in mid-2026): the
progression is **source code → agent → loop** — you now write the *loop* that drives an agent toward a
goal and checks its own work, built on the primitives Claude Code already ships (no hand-rolled bash).

Most "loops" people mean are really *loop-until-a-goal-is-met* — which is exactly what `/goal` is, so
it reads and behaves as a loop even though it's a distinct command (it just self-terminates when the
condition holds instead of running forever). `/loop` is the *recurring / interval* form.

`/goal` and `/loop` need a recent Claude Code. If typing `/goal` or `/loop` does not autocomplete,
update Claude Code (`claude update`) or fall back to a manual re-prompt loop.

## `/goal`

- Sets a completion condition (up to 4,000 chars). After each turn the configured small fast model
  (the `haiku` alias unless `ANTHROPIC_DEFAULT_HAIKU_MODEL` changes it) checks it — the built-in
  writer≠grader verifier — and starts another turn if not met.
- The evaluator **does not run commands or read files**: it judges only what Claude has surfaced in
  the transcript, so the condition must name a check whose output Claude will print ("`npm test`
  exits 0").
- The goal also ends if the evaluator judges it impossible.
- Stop with `/goal clear` (or `Ctrl+C` in `-p`); bare `/goal` shows turns, token spend and the last
  verdict.
- **No built-in token budget** — put a turn cap IN the condition ("…or stop after 15 turns").
  Evaluation tokens bill on top.
- Needs a **trusted workspace** (the evaluator is a hook) and hooks not disabled.
- Does not change the permission mode.
- [Docs](https://code.claude.com/docs/en/goal)

## `/loop`

- `/loop 5m <prompt>` = fixed interval; `/loop <prompt>` = self-paced (Claude picks a 1 min–1 h wait
  each time, and can end the loop when the work is complete); bare `/loop` = built-in maintenance
  prompt, or your `.claude/loop.md` / `~/.claude/loop.md`.
- **Stopping differs:** `Esc` stops a self-paced loop while it waits; a fixed-interval loop ignores
  `Esc`/`Ctrl+C` — ask Claude to cancel it.
- Recurring tasks expire 30 days after creation (7 days before v2.1.330).
- Waiting on a build or log? The Monitor tool streams a background script's output instead of
  polling and is often cheaper.
- [Docs](https://code.claude.com/docs/en/scheduled-tasks)

## Custom verifier subagent (any mechanism)

Spawn the grader as a subagent pinned to a cheaper model — frontmatter `model:` in a
`.claude/agents/*.md` (an alias, a full model ID, or `inherit` to match the session), or the Agent
tool's `model` param (an alias such as `sonnet`; not a full ID or `inherit`). Sonnet is the grader
floor for any judgment (see the verifier rule in SKILL.md).

## Evidence for the Sonnet grader floor

Observed twice: a media event-detection grader and an app-setup grader loop both burned several
rounds on Haiku false positives about mechanics it misread — it false-flagged correct work and
mislabeled artifacts/by-design choices as defects.

## Windows: the Ralph one-liner

The famous Ralph one-liner `while :; do cat PROMPT.md | claude; done` is a **bash** idiom
(quoted as published; the documented form for piped input is `claude -p "..."`). You rarely
need it now: `/goal` and `/loop` are native, safer (built-in evaluator + clean stop handling), and
cross-platform. If you genuinely must shell-loop on Windows, it's pwsh:
`while ($true) { Get-Content PROMPT.md | claude -p "Do the task on stdin" }` — but prefer the native
commands. Hand-rolling it when `/goal` exists loses the built-in verifier, stop handling, and trust
gating. The Ralph pattern recovers between turns by having a fresh turn re-read filesystem + git state, which is why a commit
per iteration matters.

## Off-the-shelf: goalkeeper

[`itsuzef/goalkeeper`](https://github.com/itsuzef/goalkeeper) is the closest packaged version of this
exact pattern: *durable contract-driven goal execution — a subagent judge gates completion against an
explicit Definition of Done.* It's Ralph-loop + validators (compile/test/lint) + a **fresh independent
judge subagent** that reviews the diff and progress log against a written DoD and returns
approve-or-fix-list. Reach for it when the owner wants the heavyweight, resumable, contract-first
version rather than a few lines of `/goal`. **Third-party — review the code and confirm it behaves on
your OS before installing** (it's not vetted by this pack).
