---
name: loop-engineering
description: "Run Claude in a self-verifying agentic loop via /goal and /loop - a measurable goal, a separate cheaper verifier (writer is not grader), a mechanical stop. Triggers - set this up as a loop, keep going until X, loop until this is met, leave it running while I'm away, Ralph loop, asks about /goal or /loop. Also when done is subjective (video, writing, design) - how do I measure X, I can't define done, what's the success criterion. Not one-shot tasks."
---

# Loop engineering — running Claude in a self-verifying loop

## The pattern (four parts)

1. **A loop** — Claude keeps taking turns toward a goal instead of you re-prompting each step.
2. **A skill inside the loop** — holds the checklist / rules so the loop doesn't re-spend context describing the task every turn.
3. **A separate verifier — writer ≠ grader**, usually a **cheaper** model than the worker. The load-bearing part: a loop that grades its own work is just the agent agreeing with itself.
4. **A measurable stop condition** — a mechanical predicate ("all tests in `tests/auth` pass and lint is clean"), plus a turn/budget cap so it can't run away.

Background on the "write loops, not prompts" style, and why `/goal` counts as a loop: [`references/mechanisms-detail.md`](references/mechanisms-detail.md).

## First gate: should this even be a loop?

A loop earns its keep only when the work is **open-ended toward a checkable finish line**.

- **Loop when:** iterate-until-green (tests/lint/build/typecheck must pass), a repetitive backlog to grind (migrate N files, fix N findings), or an unattended run while the owner is away.
- **Don't loop when:** the task finishes in one pass or is a single coherent edit — just do it — or when there is no mechanical way to tell it is done.
- **"My finish line is subjective"** (video editing, writing/design quality, "is this *good*?") is NOT a reason to give up — the anchor lives lower in the task, not nowhere. Go to *Finding the anchor* below first, then come back here with the anchor.

## Pick the mechanism (cheapest sufficient one wins)

`/goal` and `/loop` need a recent Claude Code; if they don't autocomplete, `claude update` or fall back to a manual re-prompt loop. Full flags, stop keys, expiry rules and the Windows shell-loop fallback: [`references/mechanisms-detail.md`](references/mechanisms-detail.md).

| Mechanism | Reach for it when | Must-know |
|---|---|---|
| **`/goal`** *(default)* | "Keep working until `<condition>` is true" in **one** workspace, attended-ish. | After each turn a small fast model (Haiku-class) checks the condition — built-in writer≠grader. It **reads only the transcript** (runs nothing), so the condition must name a check whose output Claude prints ("`npm test` exits 0"). **No token budget: put a turn cap in the condition**; evaluator tokens bill on top. Also ends if the evaluator judges the goal impossible. Stop: `/goal clear`; bare `/goal` shows turns, spend and last verdict. Needs a trusted workspace and hooks enabled. [Docs](https://code.claude.com/docs/en/goal) |
| **`/loop`** | Recurring / scheduled / self-paced upkeep ("every 15m re-run X", "check the deploy every 10 minutes"). | `/loop 5m <prompt>` = fixed interval; `/loop <prompt>` = self-paced. `Esc` stops only a self-paced loop; cancel a fixed-interval one by asking Claude. Waiting on a build/log? The Monitor tool is often cheaper than polling. Waiting for replies or a merge on GitHub? `gh-comment-watch` (in this pack) wakes only on real activity. [Docs](https://code.claude.com/docs/en/scheduled-tasks) |
| **Dynamic workflow** | Scripted generator→verifier at **scale** (dozens+ items, fan-out, agent→agent piping, a codified verify panel). | Pins a **different model per stage**. **Read `workflow-cost-discipline` BEFORE writing one** — don't silently fan out an all-Opus loop. |
| **goalkeeper** *(3rd-party)* | Durable, **contract-driven** run-until-done with a written Definition of Done and a fresh judge subagent. | Review before installing; see the reference file. |

Never hand-roll a bash Ralph loop when `/goal` exists — you lose the verifier, stop handling and trust gating.

## The verifier: writer ≠ grader

Defer to `phase-gated-model-routing` + `workflow-cost-discipline` for model choice; the rule is:

- **Fully-mechanical anchor → cheap model OK.** If "done" is a check a *script* could almost make (tests pass, lint clean, `tsc` green, exact match to a spec/reference), `/goal`'s built-in small evaluator is ideal — provided Claude prints the check's result. **Haiku is acceptable ONLY in this case.**
- **Any judgment in the grade → Sonnet floor, NEVER Haiku.** Once grading means *reading and interpreting* (does this config make sense), Haiku false-flags correct work and burns rounds. Opus only for genuinely subtle correctness/design, or for whether a finding is real when no answer key says so; one strong grader, not Opus-on-Opus.
- **Custom grader:** a subagent pinned to a cheaper model via `.claude/agents/*.md` `model:` or the Agent tool's `model` param (details in the mechanisms reference).
- **Verify the real thing, not a proxy.** Prefer an actual test/build/run (or computer-use on the real UI) over the worker asserting "looks done."

## Write a stop condition that can't run away

`/goal <condition>` is typed by the owner; unless `goal` is in your own skill list, you cannot start it. Hand them the exact line before they leave, and don't say a goal is running until its verdicts show in the transcript. `/loop` is a skill you can start yourself. The predicate must be mechanical AND bounded:

- ✅ `/goal all tests in tests/auth pass AND ruff check is clean, OR stop after 15 turns`
- ✅ `/goal grep -rl old-sdk src/legacy | wc -l prints 0 AND tsc --noEmit exits 0, OR stop after 25 turns`
- ❌ `the code is good` (unmeasurable — never terminates cleanly)

Add a **no-progress guard** ("stop if the same error repeats N turns"). Cap turns/budget *first*, then trust the loop.

## Guardrails (safety gates)

- **No irreversible / outward-facing action unattended.** Publishing, sending, spending or deleting non-recreatable data needs the owner's explicit go, inside a loop too. Scope loops to reversible/internal work (code, tests, refactors, migrations, docs); otherwise the loop must **stop and surface**. State this in the goal/skill the loop runs.
- **Commit each iteration** — a small local commit per green step, on a branch, never pushed by the loop — so a bad turn is a cheap `git reset`/`git revert` and a restarted loop can read prior progress from git.
- **Cost is real** — spend multiplies by iteration count. Budget it like a workflow (`workflow-cost-discipline`); cheap worker + cheap anchored grader is usually the same quality as all-Opus at a fraction of the cost.
- **Unattended loops stall on permission prompts.** `/goal` doesn't change the permission mode; pre-authorize the tools the loop needs or run in auto mode (the owner's choice) before walking away.
- **Security-relevant loop?** If it builds or changes an access control / guard / auth / validation boundary, run `/security-review` on the result (or have a separate fresh-context reviewer audit the diff for that boundary) before calling it done.

## Finding the anchor when 'done' is subjective

**Principle:** every task is a decomposition tree, and the leaves are always mechanical. The root ("is it good?") has no test; the leaves do — a boundary, a count, a threshold, a structural property, or a match against a reference.

> **Decompose the task until a mechanical anchor appears. Then loop at that level.**

Anchor-finding happens **inside** the loop: each turn either fixes a gap pinned to a mechanical leaf, or decomposes the failing branch one more level. "Decompose further" is a legal iteration, not a planning failure. Flowchart, the ground-truth-diff method in full, and the long anti-pattern notes: [`references/anchor-finding.md`](references/anchor-finding.md).

### Recipe

1. **Try for a top-level anchor first.** If "done" already has a mechanical test, skip to *Pick the mechanism*. Don't decompose for its own sake.
2. **No anchor? Decompose one level.** Ask "what would make me say this is NOT done?" — each answer is a branch.
3. **At each leaf, apply the mechanical test:** can a script (or a cheap model with no taste) check it without judgment, *and* is the check **independent of whatever produced the output**? Count, threshold, boundary, regex/structure match, diff against an independent reference, does-it-run/compile/parse. Yes → anchor. No → decompose that leaf again.
4. **Prefer the ground-truth diff** when you have or can cheaply build *source → known-good output* pairs: diff the result against the known-good, classify the *type* of mismatch, derive that type's mechanical test, fix, diff again. The mismatches name your anchors.
5. **Run the loop with that anchor** — it IS the stop condition (plus turn cap and writer ≠ grader).
6. **Surface the residual.** Leaves with no mechanical test (true taste calls) get stop-and-surface for a human, not a faked anchor. That honest split is the deliverable.

### Anchor anti-patterns

- **Giving up at the root** — "subjective, can't be looped" without decomposing.
- **Faking an anchor** — a measurable proxy that doesn't track the goal. Tell: anchor green, output still feels wrong → that leaf is too high; decompose it further.
- **Circular anchor** — checking an artifact against the spec, self-tests or any tool that produced it proves only that the producer obeyed itself. Re-derive ground truth from raw inputs, a fresh independent measurement of the output, or an external spec.
- **Anchor-finding as pre-work** — demanding a complete metric before turn one; let the loop discover failure modes.
- **Anchoring everything or nothing** — anchor what you can, surface the rest.

Worked example (video editing: a word-boundary proxy that went green while cuts felt wrong, then a library of shipped edits): [`references/anchor-worked-example.md`](references/anchor-worked-example.md). Dogfood validation on a weak model: [`references/decompose-dogfood-results.md`](references/decompose-dogfood-results.md).

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
