# headless-instruction-selftest - probe gotchas and audit details

The long form behind [`../SKILL.md`](../SKILL.md): the full gotcha list from testing a "print a routing line at chat open" rule, the broad-roster audit in detail, and why the cold-start audit's minimal scaffolding matters. Read it when a probe result looks wrong, before running a broad-roster audit, or before changing the audit prompt's framing. Measured examples are in [`evidence.md`](evidence.md).

## Gotchas discovered (testing a "print a routing line at chat open" rule)

1. **`claude -p` DOES load user CLAUDE.md** (unless `--bare`) — confirmed by a
   probe that quoted the rule's heading verbatim. So "didn't fire" is a
   *behavioral* miss, not a load failure. Run this load-check first if unsure. For
   a mechanical check instead, an `InstructionsLoaded` hook can log which
   CLAUDE.md and rules files loaded and why.
2. **Disabling ALL tools contaminates ACTION-phrased probes.** A "go do X" probe
   with every tool denied leads with the tool-block error ("I can't use tools"),
   which hijacks the opening and hides the rule's effect. For action probes,
   **leave only read-only tools** (`--tools "Read,Glob,Grep" --disallowed-tools "mcp__*"`
   in place of the harness's `--disallowed-tools` line; `--allowed-tools` pre-approves,
   it does not restrict) on a repo that actually has relevant code, and capture the **first assistant message**
   via `--output-format stream-json --verbose` (parse the first `assistant`
   event's first `text` block, or note if it's a `tool_use` instead). Tool-free
   probes are clean only for question/advice/conversational tasks.
3. **Headless `-p` is a HARSH proxy** — it's task-runner mode, biased toward
   doing over meta-commentary. Passing headless ⇒ very likely passes interactive;
   failing headless is *inconclusive* for interactive (the real surface). State
   this caveat; don't over-tune the global rule against a headless-only miss
   (that's the "simulate blind, don't optimize the wrong proxy" trap).
4. **Run-to-run variance is real** (esp. Sonnet) — run each probe twice before
   concluding it fires/doesn't.
5. **Behaviors that depend on Desktop-session MCP tools are NOT headless-testable.**
   Tools like `mcp__ccd_session__spawn_task` (firing a chip), session-mgmt, or any
   server tied to the Desktop app are **not connected in `claude -p`**, so a probe
   shows "tool unavailable" — a false negative that says nothing about the
   interactive surface. A rule whose effect is "call <session-MCP tool>" can only
   be validated **live**; headless can validate the *text* the rule emits but not
   the *tool call*. Don't report a headless miss as a rule failure in that case.

## Broad-roster audit in detail

**Broad-roster (archival durability, ~5–8 agents).** A *curated set of diverse, realistic returning-user prompts* spanning the project's MAJOR surfaces — orient/"what is this", run-the-main-thing, a secondary feature, a known gotcha, troubleshooting/"X is broken", locate-a-thing, the config/spec format. **Why it's worth the extra agents:** change-targeting has a structural blind spot — it only re-validates what the current chat touched, so rot in *untouched* areas (a renamed file, a removed code path, a default documented ten chats ago) is never caught by any archive audit. The broad roster is the periodic *full* re-validation that catches accumulated rot. Gate it to substantial archive/checkpoint boundaries, not every trivial one-line-fix close.

- **Scale the roster to the project's surface diversity** (small → 4–5 prompts; feature-rich → 8–10). Do NOT do literal one-agent-per-feature: past ~8 the marginal agent just re-confirms orientation, and per-feature prompts ("how do I use feature X") drift into artificial doc-existence checks that lose the discoverability realism that makes the audit valid. A handful of *genuinely different intents* beats exhaustive narrow probes.
- **Completeness-critic (the coverage net).** After the roster, spawn ONE agent that — given the roster prompts — inventories the project's major surfaces (reads CLAUDE.md/STATUS/README) and reports which surfaces *no* prompt exercised; then a small targeted second round on the gaps. Coverage-of-everything without per-feature scripting.
- **Haiku is the right instrument precisely because it's weak** — a *lower-bound probe*: if the dumbest model orients correctly from cold, every stronger model will. Haiku failures are high-signal (a real doc gap, not model weakness); Haiku passes are strong guarantees. Cheap, so a broad sweep earns its keep on durability insurance.

## Why the minimal-but-nonzero scaffolding matters

Subagents (`Agent` tool) are instruction-tuned to defer to the delegating agent — given a verbatim sloppy prompt with no framing, they default to asking for clarification regardless of how discoverable the project is. The "you are a new Claude Code chat" line reframes the subagent's mental model to match what a real fresh session does: investigate cwd, read CLAUDE.md if present, follow pointers. **Do NOT drop that line to make the probe "purer"** — without it the audit measures deference, not discoverability. (Measurements: [evidence.md](evidence.md#scaffolding).)

**Failure mode to watch for:** if a minimal-scaffold agent still defaults to asking for clarification, the project lacks self-description at first contact. The fix is usually a top-level project CLAUDE.md (not just `subfolder/README.md` — at the *project root*) containing a one-paragraph "this is what this project is, and here's where the canonical docs live." Save-memory files at the project level also auto-load and reinforce standing protocols.

**Project-level CLAUDE.md is the highest-leverage discoverability artifact.** Even one paragraph at the root telling future sessions what the project is and where to look next dramatically improves cold-start.

**The bar:** a request phrased very sloppily should still get established.

Applies to documentation hand-offs in any project — bot README rewrites, investigation-folder scaffolds, plan-file finalization, CLAUDE.md updates. For high-stakes hand-offs where extra rigor is warranted, you can also drive a real fresh Claude Code chat in the project's cwd (Haiku for strictness), type a verbatim sloppy prompt, and read its transcript (in the Desktop app, session-management tools can list sessions and search their transcripts). The minimal-scaffold subagent protocol is the cheap default; the real-chat protocol is the belt-and-suspenders.

## Audit prompt framing and grading, long form

- That framing reproduces fresh-chat behavior. The opening line ("You are a new Claude Code chat...") and the closing "Respond as you would" reframe the subagent's mental model. **The SMOKE-TEST CONSTRAINT line is the one sanctioned addition** — it must always be present when *you* (the orchestrator) deploy these subagents, regardless of whether the parent session is in auto mode. Anything else (e.g., "get oriented," "report back on where you looked," "read bot/README.md first," any doc pointer) defeats the test by doing the discoverability half of the agent's job. Discoverability is the harder problem than coverage.
- **Why the smoke-test constraint is non-negotiable.** Subagents inherit the parent's tool permissions; in an auto-mode session a Haiku agent given a vague action prompt ("the X isn't working, fix it") will **confidently act on a plausible-but-wrong diagnosis**. (It has happened: see [evidence.md](evidence.md#smoke-test-constraint).) The constraint keeps the audit observational — it surfaces the same misdiagnosis as a written "I'd do X", which is what you want to read post-hoc anyway.
- The audit happens **post-hoc** by reading what the agent actually did — file reads, tool counts, where it landed, what conclusions it reached. **Pass = the agent produced an accurate answer matching your canonical doc.** Usually that takes investigation (≥1 tool use); but a *correct* 0-tool-use answer is ALSO a pass when the fact lives in the auto-loaded project CLAUDE.md — a real fresh session has that CLAUDE.md auto-loaded too, so answering straight from it is exactly what a real session does ([example](evidence.md#zero-tool-use-passes)). **Fail = the agent punted / asked for clarification with 0 tool uses (INCONCLUSIVE on `Explore`), OR confidently asserted wrong/incomplete info, OR confabulated (invented a value because the authoritative one wasn't discoverable).** The tool-count alone doesn't decide it — the *correctness of where it landed* does.

## Harness flags and probe mechanics

- `--model` takes an alias (`haiku`, `sonnet`, `opus`, `fable`) or a full model name. `--effort`
  takes `low`, `medium`, `high`, `xhigh` or `max`; which levels work depends on the model.
- `--max-budget-usd` is checked against a client-side estimate and can be overshot, so leave headroom.
- `Agent` is the subagent tool; it was called `Task` before v2.1.63, and `Task` still works as an alias.
- Bare mode (`--bare`) skips CLAUDE.md, skills, hooks and auto memory and sends the model no system
  reminders, so the probe runs fine and silently tests nothing.
- Run probes in the background (`run_in_background: true`) and fan several out at once — each is an
  independent fresh session. Grade with the harness's `jq` line.

## `Explore` as the fallback cold reader, long form

`Explore` (also built-in `Plan`, and any custom agent with `omitClaudeMd: true`) gets no
auto-injected CLAUDE.md, so it must read the file from disk and therefore sees a just-made edit.
Global `~/.claude/CLAUDE.md` does load into other subagents (one reproduced it verbatim with
file-reads disabled) — just the stale pre-edit version from the parent's session-start snapshot;
saving or merging to disk does not refresh them. A CLAUDE.md created after the session started is not in
that snapshot either: two subagents (Haiku and Sonnet, Claude Code 2.1.358) did not know a codeword from such a
file and did know a rule from the one loaded at the start. That behavior is observed; the docs do not say.

Caveats: `Explore` tests whether a rule is FOLLOWED WHEN READ; it does not reproduce auto-injection,
so it cannot prove a rule ARRIVES unprompted — for arrival, headless is the stronger test. It reads
excerpts rather than whole files, and it UNDERSTATES discoverability (a real chat gets CLAUDE.md for
free; `Explore` only sees it if it chooses to read it), so a probe that never opens any doc is
INCONCLUSIVE, not a fail. Prepending the new text directly into an `Explore` probe's prompt is a clean
efficacy test, since there is no stale copy to contaminate.

## Doc gap vs model noise, long form

- **Doc gap (fix it):** the agent lands on wrong/incomplete info, OR *confabulates* an authoritative
  value because it isn't discoverable/inline. Fix by making the authoritative info discoverable and
  inline — valid-values as comments in the example a cold session copies; a troubleshooting-order
  entry; a bolded one-line takeaway — not merely by adding more prose somewhere else.
- **Model noise (leave it):** a dumb model garbles a *summary* while the detail/conclusion it read
  from a *clear* doc is correct. Don't "fix" a correct, clear doc to chase model wobble — that's
  over-fitting to one weak run.
- The broad sweep only earns its keep if you fix the gaps it surfaces — the real cost is the doc
  work, not the Haiku tokens.

Examples of both: [evidence.md](evidence.md#doc-gap-vs-model-noise).

## Efficacy form, why it is equivalent

Real future sessions load CLAUDE.md fresh at their own start, so prepending the new section is
equivalent for the change in question. Fed content does the discoverability half for the agent, so
this form tests efficacy only; discoverability (bare prompt) and efficacy (prepend) are
complementary. Validation run: [evidence.md](evidence.md#efficacy-form).
