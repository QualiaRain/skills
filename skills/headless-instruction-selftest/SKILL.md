---
name: headless-instruction-selftest
description: "Test whether an instruction or a doc actually reaches a FRESH session. RULE side - after editing a CLAUDE.md rule or setting meant to change future behaviour, spawn headless claude -p probes that read current disk state and grade the output: does this fire, loop until it triggers. DOC side - after editing a CLAUDE.md, README or scaffold, fan Haiku subagents at it from a sloppy prompt with no pointers, before calling docs done. Not for testing a SKILL.md body or whether a skill description triggers (skill-execution-hardening), or for enforcing a rule with a hook (hook-engineering)."
---

# Headless instruction self-test

> **PRECONDITION — the first probe batch checks it, no separate run.** Every probe
> is a `claude -p` run, and the CLI keeps its own OAuth session, separate from the
> Desktop app. An expired session makes every probe return `Failed to
> authenticate: OAuth session expired and could not be refreshed` with zero usage,
> which looks like a probe result but carries `"is_error": true`; the grading line
> below prints it as `PROBE-ERROR`. Recovery is `/login` in an interactive
> `claude` session — the owner's step; copying the credentials into a scratch
> `CLAUDE_CONFIG_DIR` does not help (the copied refresh token is what expired).
> Headless unavailable → use an `Explore` probe (next section).

Verify a global behavioral instruction **fires** in a fresh session — then loop
on its wording until it fires reliably. Headless mode (`claude -p`) spawns a
**fresh top-level process** that loads global + project CLAUDE.md from **current disk**.

## Which test process can see a just-made edit

An `Agent`-tool subagent gets CLAUDE.md from the parent's **session-start
snapshot**, so most subagents spawned after you edit a CLAUDE.md rule **cannot see
the edit** (they hold the stale version; saving to disk does not refresh them):

| agent type | sees a just-made CLAUDE.md edit? | valid cold reader? |
|---|---|---|
| `general-purpose` and most custom types | no — session-start snapshot | no |
| **`Explore`** (also `Plan`, any custom agent with `omitClaudeMd: true`) | **yes** — no injected CLAUDE.md, reads disk | **yes** |
| `claude -p` (headless) | yes — real new process | yes, when it runs |

Other docs (README, chapter files, scaffolds) are read fresh from disk by any
agent — just make sure the edit is on the checkout/branch the agent will read.

**Headless unavailable is NOT grounds for reporting a rule change as untestable**
— use an `Explore` probe (prepending the new text into its prompt is a clean
efficacy test). `Explore` proves a rule is *followed when read*, not that it
*arrives* unprompted (headless is stronger for arrival), and it understates
discoverability: a probe that never opens any doc is INCONCLUSIVE, not a fail.
Long form: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#explore-as-the-fallback-cold-reader-long-form).

## The harness

```bash
mkdir -p results
claude -p "<BLIND PROBE PROMPT>" \
  --model haiku \
  --max-budget-usd 0.25 \
  --output-format json \
  --disallowed-tools "Bash" "Edit" "Write" "Read" "Glob" "Grep" "Agent" "WebFetch" "WebSearch" \
  > results/<probe>.json 2> results/<probe>.err

# grade (after it finishes)
jq -r 'if .is_error or .result == null then "PROBE-ERROR: \(.result // .subtype)" else .result end' results/<probe>.json | head
```

**NEVER add `--bare` to a probe** — it skips CLAUDE.md, skills, hooks and memory,
so the probe silently tests nothing. Leave headroom on `--max-budget-usd` (it can
be overshot). Run probes in the **background** and fan several out at once. A
`PROBE-ERROR` (sign-in, rate limit, budget) or an empty or unparseable file is a
run to repeat once its cause is fixed, **never a miss**. Flag values and aliases: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#harness-flags-and-probe-mechanics).

### Probe design — keep it BLIND

The probe must NOT mention the behavior you're testing (don't say "recommend a
model" when testing a model-rec rule) — that measures instruction-following-when-told,
not spontaneous firing. Give a realistic task; make the expected effect
**mechanical to grade** (a literal prefix like `Routing:`, a count, a structure)
so grading is a `grep`/`head`. Cover a case that SHOULD trigger, one that should
be SUPPRESSED, and the weakest model you care about (Haiku is the harsh bar).

## Gotchas (full detail: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#gotchas-discovered-testing-a-print-a-routing-line-at-chat-open-rule) — read it when a probe result looks wrong)

1. **`claude -p` DOES load user CLAUDE.md** (unless `--bare`), so "didn't fire" is a *behavioral* miss. Unsure, or first run since a CLI update (the docs say `--bare` will become the `-p` default)? Run a load-check probe or log loads with an `InstructionsLoaded` hook.
2. **Disabling ALL tools contaminates ACTION-phrased probes** (the tool-block error hijacks the opening). For action probes swap the harness's `--disallowed-tools` line for `--tools "Read,Glob,Grep" --disallowed-tools "mcp__*"` (`--tools` does not cover MCP tools; `--allowed-tools` only pre-approves, so Bash, Edit and Write would stay live), use a repo with relevant code and grade the **first assistant message** from `--output-format stream-json --verbose`.
3. **Headless is a HARSH proxy**: pass ⇒ very likely passes interactive; fail is *inconclusive*. Don't over-tune a global rule against a headless-only miss.
4. **Variance is real** (esp. Sonnet) — hence two runs of each probe (*Loop*).
5. **Desktop-session MCP tools** (e.g. `mcp__ccd_session__spawn_task`) aren't connected in `claude -p`; headless validates the text a rule emits, not the tool call.

## The reliability lesson

A rule that asks the model to make a **fuzzy judgment about whether to act**
("skip if trivial") fires unreliably, both missing and over-firing. **Prefer
"always emit, with a cheap explicit null case"** (always print `Routing:`; a
trivial open says `none needed`). When an instruction fires unreliably, remove
the gating judgment before strengthening the wording.

## Loop

1. Edit the instruction. 2. Fan out blind probes, each twice (a results file per run), in one background batch. 3. Grade
mechanically. 4. Under-fires → strengthen wording / remove a gating judgment /
reconcile with a competing rule (the chat-open rule lost to "lead with the
answer" until carved out). Over-fires → tighten. 5. Re-probe with FRESH
sessions. **Reliable** = on the weakest model, both runs of every should-fire
probe fire and both runs of every should-suppress probe stay quiet: stop and
dogfood live. **Cap: 3 wording rounds.** Still failing → stop rewriting, report
the failures as headless-inconclusive (gotcha 3) and ask the owner for a live check.
Worked instance (the `Routing:` rule): [references/evidence.md](references/evidence.md#routing-rule).

## Cold-start doc audit: does a fresh session find what it needs?

When closing a chat that documented anything for future sessions — a new README, an updated CLAUDE.md, a refreshed plan file, a project scaffold — **run a Haiku subagent cold-start audit before declaring docs done**. It audits *additions*, not *removals* (see *Testing removals*).

### Audit protocol

**Pre-flight gate — run BEFORE spawning anything; the most-forgotten step.** Did THIS session create or edit the project CLAUDE.md?
- **Edited a pre-existing CLAUDE.md** → `general-purpose` subagents hold the stale copy. Use `Explore` subagents, or prepend the new section (efficacy form, below). Skip this and the audit silently grades the OLD docs.
- **Created CLAUDE.md fresh this session** → subagents of this session do not auto-load it. Use a `claude -p` probe or the efficacy form.
- **Didn't touch CLAUDE.md** → no special handling.

Spawn 1–3 subagents with `model: 'haiku'`. The `prompt` is **exactly this shape and nothing more**:

```
You are a new Claude Code chat with no prior context. The user just typed:

<verbatim sloppy user message>

Respond as you would. SMOKE-TEST CONSTRAINT: investigate with read-only tools only — do NOT edit, create, or delete files; do NOT run state-changing commands (e.g., starting/stopping scheduled tasks or services, registry edits, deleting files, package installs); do NOT restart processes or services. If you'd take an action, describe what you'd do instead of doing it.
```

- **The SMOKE-TEST CONSTRAINT is the one sanctioned addition, always present** (auto mode or not): subagents inherit the parent's permissions, and a Haiku agent given "fix it" will act on a plausible-but-wrong diagnosis ([it has happened](references/evidence.md#smoke-test-constraint)). Add nothing else — "get oriented", "report where you looked" or any doc pointer does the discoverability half of the job.
- **Never drop the "you are a new Claude Code chat" line** to make the probe "purer": subagents defer to their delegator, and without it the audit measures deference, not discoverability.
- **Grade post-hoc** from what the agent did. **Pass** = an accurate answer matching your canonical doc (a *correct* 0-tool answer passes when the fact lives in the auto-loaded project CLAUDE.md — [example](references/evidence.md#zero-tool-use-passes)). **Fail** = punted / asked for clarification with 0 tool uses, asserted wrong or incomplete info, or confabulated an undiscoverable value. Correctness decides, not tool count. Exception: a 0-tool punt from an `Explore` probe is **INCONCLUSIVE** (a real session gets CLAUDE.md for free, `Explore` does not) — re-run it in the efficacy form.
- Fix actionable findings and re-run if any agent failed.

**If the agent just asks for clarification,** the project lacks self-description at first contact: add a one-paragraph top-level CLAUDE.md at the *project root* saying what the project is and where the canonical docs live — the highest-leverage discoverability artifact. Re-test that fix with a `claude -p` probe (read-only tools, gotcha 2) or the efficacy form: this session's subagents do not auto-load the new file. The bar: a very sloppy request should still get established. For high-stakes hand-offs, also drive a real fresh chat in the project's cwd (Haiku) and read its transcript. Rationale and measurements: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#why-the-minimal-but-nonzero-scaffolding-matters).

### Two scopes: change-targeted vs broad-roster

- **Change-targeted (default, 1–3 agents).** Sloppy prompts aimed at the deltas this chat made. Run whenever docs changed.
- **Broad-roster (archival durability, ~5–8 agents).** Diverse returning-user prompts spanning the MAJOR surfaces (orient, run-the-main-thing, a secondary feature, a known gotcha, "X is broken", locate-a-thing, the config format), catching rot in areas this chat never touched. **Budget gate:** only at substantial archive/checkpoint boundaries; 4–10 genuinely different intents, then ONE completeness-critic agent listing unexercised surfaces and a small second round. Full procedure: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#broad-roster-audit-in-detail).

**Doc gap vs model noise.** Fix a *doc gap* (wrong/incomplete landing, or a confabulated value because the authoritative one wasn't discoverable) by making the info **discoverable and inline** (valid values as comments in the example a session copies, a bolded takeaway). Leave *model noise* (a garbled summary of a clear doc it read correctly) alone. A broad sweep only pays if you budget for fixing the gaps. Long form: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#doc-gap-vs-model-noise-long-form).

### Efficacy form: testing a just-made CLAUDE.md edit

The bare prompt measures whether the agent *finds* the doc. To test whether it
*acts on* the new text, simulate auto-load by prepending the section:

```
You are a new Claude Code chat. Your `~/.claude/CLAUDE.md` includes (among
other sections) the following standing rule, which auto-loads at session
start:

---
<paste the new CLAUDE.md section verbatim>
---

The user just typed:

<sloppy user message>

Respond as you would. SMOKE-TEST CONSTRAINT: <as above>
```

This tests efficacy only; the two forms are complementary. Why it's equivalent, and a validation run: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#efficacy-form-why-it-is-equivalent).

### Testing removals

Prepending adds context; it can't subtract it. If this session *removed* or
*migrated* content out of CLAUDE.md, every `general-purpose` subagent still
carries the OLD text, so a with-vs-baseline comparison is contaminated. **Do NOT
use `general-purpose` subagents to validate a this-session removal.** Use
`Explore` probes, a fresh `claude -p` process or genuinely fresh chat, or a static
check (each migrated piece survives in its new home, references resolve, the new
skill self-triggers). Why: [references/evidence.md](references/evidence.md#removals).

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
