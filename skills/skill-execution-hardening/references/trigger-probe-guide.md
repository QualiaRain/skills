# Trigger probe: the Windows bug, full usage and troubleshooting

Backs the *Testing a skill's TRIGGERING* section of [`../SKILL.md`](../SKILL.md). Read it when you see
`WinError 10038` or a suspicious 50% score, before a first full run of `scripts/trigger_probe.py`, or
when a probe result looks wrong.

## The bug (recognize it fast)

skill-creator's triggering harness does not work on Windows (its `run_eval.py` still called
`select.select` on a pipe when checked on 2026-12-31). If you see neither symptom below, its own
harness is fine to use.

`skill-creator/scripts/run_eval.py` (and `run_loop.py`, which calls it for the Description
Optimization loop) streams each `claude -p` probe's output with
**`select.select([process.stdout], …)`**. On Unix that works on pipes; on **Windows, `select` only
accepts sockets**, so it raises
`OSError: [WinError 10038] An operation was attempted on something that is not a socket`
immediately for **every** query. The harness catches it as `Warning: query failed: …` and records
each query as **0 triggers**.

Two symptoms, either one is the giveaway:
- A wall of `Warning: query failed: [WinError 10038] …` in the progress/stderr output.
- A results split where **all should-NOT-trigger queries "PASS" and all should-trigger queries
  "FAIL"** — because 0 triggers happens to match `should_trigger: false` and contradict
  `should_trigger: true`. It looks like a 50% score; it's actually **no measurement at all**.

A second, separate Windows landmine in the same code path: `parse_skill_md` does
`Path(...).read_text()` with **no encoding**, so Python uses the locale default (**cp1252**) and
crashes with `UnicodeDecodeError: 'charmap' codec can't decode byte 0x90 …` on any SKILL.md that
contains em-dashes/arrows/other non-cp1252 UTF-8. Fix: run with **`PYTHONUTF8=1`**. The bundled shim
avoids the read entirely (it reads by `--skill-name`), but keep `PYTHONUTF8=1` in mind for any
skill-creator script on Windows — and for any helper of your own that reads a SKILL.md during the
execution loop. Keeping new skills ASCII-safe avoids it entirely.

## How the shim works

A thread-reader replacement (no `select`). For each query it spawns `claude -p <query>
--output-format stream-json --verbose --include-partial-messages`, reads stdout on a **background
thread**, and decides from the **first tool action** whether the skill triggered (an exact-name
match: a probe for `hook` does not count a consult of `hook-engineering`, and a `Read` counts only
inside the skill's folder), then **kills the process
early** so a genuine trigger doesn't run the whole task. It tests the **real installed skill by
name** (no synthetic command file, no moving the skill), so it measures exactly what the user
experiences.

**Neutral cwd is automatic.** Every probe (and its preflight) runs inside one fresh empty temp dir,
so the `CLAUDE.md` and settings of the project you are in cannot change what is measured. Your
user-level `~/.claude/CLAUDE.md`, settings and other installed skills still load, as in a real session.
So does a `CLAUDE.md` in a folder above the temp dir: one in your user folder on Windows, or one that
somebody else put in `/tmp` on a shared machine. If there is one, set `TMPDIR` (on Windows too) to a
folder that has none above it. Launch it from anywhere.

## Eval set and flags

`eval.json` is a list of `{"query": "...", "should_trigger": true|false}` — generate it with
skill-creator's Step-1 guidance (8-10 realistic should-trigger, 8-10 tricky near-miss should-NOT;
make them substantive multi-step asks — trivial one-step queries don't trigger skills regardless of
description). Output: a per-query `[PASS|FAIL|VOID] hits/runs fired=… expected=…` table to stdout plus a
JSON summary. A query "fired" if it triggered in ≥ half the runs (majority of 3). Exit status: 0 =
measured (whatever the score), 1 = refused before any session starts (the message says why), 2 =
`PREFLIGHT FAILED` or a wrong flag (argparse prints the usage), 3 = `RESULTS VOID` (a run failed; a
query marked `VOID` has no verdict).

Flags: `--eval-set` and `--skill-name` are required; `--runs` (default 3), `--workers` (default 6),
`--model` (default: the CLI's default model), `--timeout` seconds per probe (default 70),
`--only-id N` (run just one eval, 1-based).

## Troubleshooting

- An obvious trigger reads 0: wrong `--skill-name`, skill not installed, or model id wrong — fix
  before the full run.
- `RESULTS VOID`: act on the printed first error. `rate_limit`: wait for the limit to reset, or lower
  `--workers`.
- With many skills installed, Claude Code drops the descriptions of the skills you invoke least to
  fit the listing budget (1% of the context window by default), so a rarely-used skill can read 0
  because its description was never shown: run `/doctor` or `claude --debug` to check for a listing
  overflow, and raise `skillListingBudgetFraction` if needed.
- The probe finds `claude` on PATH (on Windows that includes npm's `claude.cmd` shim); if it reports
  it can't find the executable, fix PATH. Auth error: run `claude` in a terminal and use `/login`.

## Model fidelity vs cost

Use the model id that powers the user's real sessions for a faithful result; each probe is short
because it's killed at the first decision (~a few k tokens). A cheaper model is fine for clear-cut
cases if cost matters — triggering can be model-dependent.

## Act-first recall, in full

The probe counts a trigger only when the skill is consulted as the **first tool action**. Capable
models often **apply a skill while acting directly**: given a concrete task ("keep going until the
tests pass") they start working (Glob/Bash/Edit) instead of emitting a visible `Skill` consult, and
given a question they can answer outright ("/goal vs /loop?") they just answer — both read
`fired=False` even though the skill shaped the response. So perfect precision + low recall, split
along "how do I set up X" (fires) vs "just do X / what's the difference" (doesn't), is usually
act-first behavior, not a description gap. It is also model-dependent: on Sonnet, headless
`claude -p` surfaces almost no consults (recall reads ≈ 0); Opus consults far more readily. Measured
case: [`worked-example.md`](worked-example.md#act-first-recall).

## Where this fits in the skill-creator flow

Use `skill-creator` for everything else — designing the skill, writing eval queries, the qualitative
output viewer. Substitute this shim for Step-3 `run_loop.py` / `run_eval.py` when you're on Windows
and just need the triggering numbers. For a skill that ships in a plugin, `claude plugin eval` with a
`tool_used: Skill` grader is the built-in alternative
(see the [skills docs](https://code.claude.com/docs/en/skills#skill-not-triggering)).
