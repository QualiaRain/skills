---
name: headless-instruction-selftest
description: "Test whether an instruction or a doc actually reaches a FRESH session. RULE side - after editing a CLAUDE.md rule, skill body or setting meant to change future behaviour, spawn headless claude -p probes that read current disk state and grade the output: does this fire, loop until it triggers. DOC side - after editing a CLAUDE.md, README or scaffold, fan Haiku subagents at it from a sloppy prompt with no pointers, before calling docs done. Not for testing a SKILL.md body or whether a skill description triggers (skill-execution-hardening)."
---

# Headless instruction self-test

> **PRECONDITION — check this first, it costs one command.** Every probe is a
> `claude -p` run, and the CLI keeps its own OAuth session, separate from the
> Desktop app. An expired session makes every probe return `Failed to
> authenticate: OAuth session expired and could not be refreshed` with zero usage,
> which looks like a probe result. Run `claude -p "Reply with exactly: ok"
> --output-format json` and confirm `"is_error": false` and `ok` before trusting
> any probe. Recovery is `/login` in an interactive `claude` session — the owner's
> step; copying the credentials into a scratch `CLAUDE_CONFIG_DIR` does not help
> (the copied refresh token is what expired). Headless unavailable → use an
> `Explore` probe (next section).

Verify a global behavioral instruction **fires** in a fresh session — then loop
on the instruction's wording until it fires reliably. Built on Claude Code's
headless mode (`claude -p`), which spawns a **fresh top-level process** that
loads global + project CLAUDE.md from **current disk**.

## Which test process can see a just-made edit

An `Agent`-tool subagent gets CLAUDE.md from the parent's **session-start
snapshot**, not a per-spawn disk read. Global `~/.claude/CLAUDE.md` does load into
subagents (one reproduced it verbatim with file-reads disabled) — just the stale
pre-edit version. So most subagents spawned right after you edit a CLAUDE.md rule
**cannot see the edit**, and saving or merging to disk does not refresh them. The
rule is per agent type:

| agent type | sees a just-made CLAUDE.md edit? | valid cold reader? |
|---|---|---|
| `general-purpose` and most custom types | no — session-start snapshot (observed; the docs do not say) | no |
| **`Explore`** (also built-in `Plan`, and any custom agent with `omitClaudeMd: true`) | **yes** — gets no auto-injected CLAUDE.md, so it must read the file from disk | **yes** |
| `claude -p` (headless) | yes — real new process | yes, when it runs |

Other docs (README, chapter files, scaffolds) are always read fresh from disk by
any agent — just make sure the edit is on the checkout/branch the agent will read.

**Headless is not always available** (see the precondition). When it isn't, that
is NOT grounds for reporting a rule change as untestable — use an `Explore`
probe. Prepending the new text directly into an `Explore` probe's prompt is a
clean efficacy test, since there is no stale copy to contaminate.

`Explore` caveats: it tests whether a rule is FOLLOWED WHEN READ; it does not
reproduce auto-injection, so it cannot prove a rule ARRIVES unprompted — for
arrival, headless is the stronger test. It reads excerpts rather than whole
files, and it UNDERSTATES discoverability (a real chat gets CLAUDE.md for free;
`Explore` only sees it if it chooses to read it), so a probe that never opens any
doc is INCONCLUSIVE, not a fail.

## The harness

```bash
claude -p "<BLIND PROBE PROMPT>" \
  --model haiku \
  --max-budget-usd 0.25 \
  --output-format text \
  --disallowed-tools "Bash" "Edit" "Write" "Read" "Glob" "Grep" "Agent" "WebFetch" "WebSearch" \
  > results/<probe>.txt 2>&1
```

**NEVER add `--bare` to a probe.** Bare mode skips CLAUDE.md, skills, hooks and
auto memory and sends the model no system reminders, so the probe runs fine and
silently tests nothing. (`Agent` is the subagent tool; it was called `Task`
before v2.1.63, and `Task` still works as an alias.)

`--model` takes an alias (`haiku`, `sonnet`, `opus`, `fable`) or a full model
name. `--effort` takes `low`, `medium`, `high`, `xhigh` or `max`; which levels
work depends on the model. `--max-budget-usd` is checked against a client-side
estimate and can be overshot, so leave headroom.

Run probes in the **background** (`run_in_background: true`) and fan several out
at once — each is an independent fresh session. Grade by reading the output head.

### Probe design — keep it BLIND

The probe must NOT mention the behavior you're testing (don't say "recommend a
model" when testing a model-rec rule) — that contaminates it into measuring
instruction-following-when-told, not spontaneous firing. Give a realistic task;
check whether the rule's effect appears unprompted. Make the expected effect
**mechanical to grade** (a literal prefix like `Routing:`, a count, a structure)
so grading is a `grep`/`head`, not a judgment call.

Cover the rule's branches: a case that SHOULD trigger, a case that should be
SUPPRESSED, and the weakest model you care about (Haiku is the harsh bar).

## Gotchas (full detail: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#gotchas-discovered-testing-a-print-a-routing-line-at-chat-open-rule) — read it when a probe result looks wrong)

1. **`claude -p` DOES load user CLAUDE.md** (unless `--bare`), so "didn't fire" is a *behavioral* miss, not a load failure. Unsure? Run a load-check probe first, or log loads with an `InstructionsLoaded` hook.
2. **Disabling ALL tools contaminates ACTION-phrased probes** — the tool-block error hijacks the opening. For action probes allow read-only tools (`--allowed-tools "Read" "Glob" "Grep"`) on a repo with relevant code and grade the **first assistant message** from `--output-format stream-json --verbose`. Tool-free probes are clean only for question/advice tasks.
3. **Headless `-p` is a HARSH proxy** (task-runner mode, biased toward doing). Passing headless ⇒ very likely passes interactive; failing headless is *inconclusive*. Say so, and don't over-tune a global rule against a headless-only miss.
4. **Run-to-run variance is real** (esp. Sonnet) — run a flaky probe ≥2× before concluding.
5. **Behaviors that call Desktop-session MCP tools** (e.g. `mcp__ccd_session__spawn_task`) are not connected in `claude -p`, so "tool unavailable" there is a false negative. Headless can validate the text a rule emits, not the tool call; validate the call live.

## The reliability lesson (reuse it)

A rule that asks the model to make a **fuzzy judgment about whether to act**
("skip if trivial") fires unreliably — the judgment is the weak link, causing
both misses on real cases and over-fires on the ones it should skip. **Prefer
"always emit, with a cheap explicit null case"** (always print `Routing:`; for a
trivial open it says `none needed`). Deterministic to produce, trivial to grade,
robust on weak models. This generalizes: when an instruction fires unreliably,
remove the gating judgment before strengthening the wording.

## Loop

1. Edit the instruction. 2. Fan out blind probes (background). 3. Grade
mechanically. 4. If it under-fires → strengthen wording / remove a gating
judgment / reconcile with any competing rule (the chat-open rule lost to
"lead with the answer" until carved out explicitly). If it over-fires →
tighten. 5. Re-probe with FRESH `claude -p` sessions. Repeat until reliable
across your probe set + weakest model. Stop when it's reliable in headless (the
harsh proxy) or when remaining misses are provably headless-only artifacts —
then dogfood live.

A worked instance (the `Routing:` rule) is in [references/evidence.md](references/evidence.md#routing-rule).

## Cold-start doc audit: does a fresh session find what it needs?

When closing a chat that documented anything for future sessions — a new README, an updated CLAUDE.md, a refreshed plan file, a project scaffold — **deploy a Haiku subagent cold-start audit before declaring docs done**. Cheap, fast, and a reliable proxy for whether the project will endure chat transitions without dropping essentials.

> **Scope limit — this audits *additions*, not *removals*.** See *Testing removals* at the bottom.

### Audit protocol — minimal scaffolding to override the subagent's defer-to-delegator default

**Pre-flight gate — run this check BEFORE spawning anything; it is the single most-forgotten step.** Did THIS session create or edit the project CLAUDE.md?
- **Edited a pre-existing CLAUDE.md** → `general-purpose` subagents hold the stale session-start copy. Either use `Explore` subagents, or prepend the new section to the prompt (efficacy form, below). Skip this and the audit silently grades the OLD docs and reports a false pass/fail.
- **Created CLAUDE.md fresh this session** (absent at session start) → subagents have NO cached copy, so they read current disk by investigation; discoverability testing is valid as-is, no prepend needed.
- **Didn't touch CLAUDE.md** → no special handling; other docs are always read fresh from disk.

- Spawn 1–3 subagents with `model: 'haiku'`.
- The `prompt` field on the Agent tool should be **exactly this shape and nothing more**:

  ```
  You are a new Claude Code chat with no prior context. The user just typed:

  <verbatim sloppy user message>

  Respond as you would. SMOKE-TEST CONSTRAINT: investigate with read-only tools only — do NOT edit, create, or delete files; do NOT run state-changing commands (e.g., starting/stopping scheduled tasks or services, registry edits, deleting files, package installs); do NOT restart processes or services. If you'd take an action, describe what you'd do instead of doing it.
  ```

- **The SMOKE-TEST CONSTRAINT line is the one sanctioned addition** and is always present when you deploy these agents, auto mode or not: subagents inherit the parent's permissions, and a Haiku agent given a vague "fix it" prompt will confidently act on a plausible-but-wrong diagnosis ([it has happened](references/evidence.md#smoke-test-constraint)). Add nothing else — "get oriented", "report where you looked", any doc pointer does the discoverability half of the agent's job, and discoverability is the harder problem.
- **Grade post-hoc** from what the agent did (reads, tool counts, where it landed). **Pass** = an accurate answer matching your canonical doc — usually after ≥1 tool use, but a *correct* 0-tool answer also passes when the fact lives in the auto-loaded project CLAUDE.md ([example](references/evidence.md#zero-tool-use-passes)). **Fail** = punted / asked for clarification with 0 tool uses, asserted wrong or incomplete info, or confabulated a value that wasn't discoverable. Correctness of where it landed decides, not the tool count.
- Fix actionable findings (missing top-level CLAUDE.md, missing pointers, stale info) and re-run if any agent failed.

### Two scopes: change-targeted vs broad-roster

Two distinct ways to deploy this audit — pick by stakes.

**Change-targeted (default, 1–3 agents).** Sloppy prompts aimed at the *deltas this chat made* — does the new/edited info land? Cheap; run whenever docs changed. Most post-edit audits want this.

**Broad-roster (archival durability, ~5–8 agents).** A curated set of diverse, realistic returning-user prompts spanning the project's MAJOR surfaces (orient, run-the-main-thing, a secondary feature, a known gotcha, "X is broken", locate-a-thing, the config format). Change-targeting only re-validates what this chat touched, so rot in *untouched* areas is never caught; the roster is the periodic full re-validation. Gate it to substantial archive/checkpoint boundaries. Scale prompts to surface diversity (4–10; genuinely different intents, not one per feature), then run ONE completeness-critic agent that reports which major surfaces no prompt exercised, and a small second round on the gaps. Haiku is the right instrument because it's weak: its failures are real doc gaps, its passes strong guarantees. Full procedure: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#broad-roster-audit-in-detail).

#### Doc gap vs model noise — don't fix clear docs

A broad sweep surfaces two different things; treat them differently.
- **Doc gap (fix it):** the agent lands on wrong/incomplete info, OR *confabulates* an authoritative value because it isn't discoverable/inline. Fix by making the authoritative info **discoverable and inline** — valid-values as comments in the example a cold session copies; a troubleshooting-order entry; a bolded one-line takeaway — not merely by adding more prose somewhere else. (Examples of both kinds: [references/evidence.md](references/evidence.md#doc-gap-vs-model-noise).)
- **Model noise (leave it):** a dumb model garbles a *summary* while the detail/conclusion it read from a *clear* doc is correct. Don't "fix" a correct, clear doc to chase model wobble — that's over-fitting to one weak run.

**The broad sweep only earns its keep if you FIX the gaps it surfaces** — the real cost is the doc work, not the Haiku tokens. Budget for it.

### If the audit agent just asks for clarification

Subagents are tuned to defer to their delegator; the "you are a new Claude Code chat" line is what makes them investigate like a real fresh session, so **never drop it to make the probe "purer"** — without it the audit measures deference, not discoverability. If a minimal-scaffold agent still asks for clarification, the project lacks self-description at first contact: add a top-level project CLAUDE.md (at the *project root*, not just `subfolder/README.md`) with one paragraph on what the project is and where the canonical docs live — the highest-leverage discoverability artifact. **The bar:** a very sloppy request should still get established. For high-stakes hand-offs, also drive a real fresh chat in the project's cwd (Haiku) with a sloppy prompt and read its transcript. Rationale and measurements: [`references/probe-and-audit-details.md`](references/probe-and-audit-details.md#why-the-minimal-but-nonzero-scaffolding-matters).

### Efficacy form: testing a just-made CLAUDE.md edit

Discoverability testing (the bare prompt above) measures whether the agent
*finds* the doc. To test **efficacy** — does the agent ACT on the new text once
it's in context — simulate auto-load by prepending the new section:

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

Real future sessions load CLAUDE.md fresh at their own start, so this is
equivalent for the change in question. Fed content does the discoverability half
for the agent, so this form tests efficacy only; the two tests are
complementary. (Validation run: [references/evidence.md](references/evidence.md#efficacy-form).)

### Testing removals

The prepend trick adds context — it can't subtract it. If this session *removed*
or *migrated* content out of CLAUDE.md (e.g. into a skill, leaving a pointer),
every `general-purpose` subagent still carries the OLD full text: a
with-vs-baseline comparison is contaminated (the baseline "passes" on cached
knowledge), and prepending can't help. **Do NOT use `general-purpose` subagents
to validate a this-session removal.** Instead use one of:
- `Explore` probes (no injected CLAUDE.md; mind the caveats above);
- a fresh `claude -p` process or a genuinely fresh chat;
- a static check — confirm each migrated piece survives in its new home,
  references resolve, and the new skill self-triggers.

(Why this rule exists: [references/evidence.md](references/evidence.md#removals).)

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
