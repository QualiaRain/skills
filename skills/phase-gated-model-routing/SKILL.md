---
name: phase-gated-model-routing
description: "Budget-aware model and effort routing for the SESSION across phases - phase the work, run each phase on the cheapest sufficient model, escalate on tripwires, verify with a fresh-context agent. Use at the START of a multi-phase task, on what model should this run on, which effort, running low on usage, escalate or de-escalate, or one subagent's model. Also to design a cheap escalation-ladder eval instead of a full grid - do I need Opus or will Sonnet do, benchmark these models. Not for fan-out or workflow launches (workflow-cost-discipline) or per-turn context cost (token-efficiency-sweep)."
---

# Phase-Gated Model Routing

Spend Fable's intelligence where it's uniquely valuable (planning, synthesis, mistake-catching), and run everything else on the cheapest model+effort that can traverse it — without burning the savings on cache churn or interrupting the owner more than necessary.

**Tier names.** "Fable" below means the top tier, above Opus. If your account doesn't offer it, read every "Fable" as **Opus**, the strongest model you can pick.

## The economics this is built on (re-checked against the Claude Code and pricing docs, late 2026)

| Fact | Consequence |
|---|---|
| Prompt cache is **model-scoped** — switching models re-reads the whole conversation uncached at the new model's input rate, then re-caches (cache write costs 1.25× base input on the 5-minute TTL, 2× on the 1-hour TTL) | Swap cost scales with context length. Swap down EARLY while the convo is short |
| Cache TTL depends on billing. **Main conversation on a Claude subscription within plan usage: 1 hour.** API key, cloud provider, or usage credits past the plan: 5 minutes. Subagents and workflow agents: 5 minutes by default either way (`promptCacheTtl` / `subagentPromptCacheTtl` change them) | On a subscription the cache usually survives a human-paced pause, so a swap at a phase boundary costs the **full re-read** at the new model's rate. On a 5-minute TTL a pause has usually expired the cache already, so the boundary swap costs only the rate delta + re-write premium. Either way the money-loser is **mid-phase** swapping/thrashing |
| Effort and cache: on Fable 5.1+, Opus 5.5+, Sonnet 5.5+ and Haiku 5.5, with an API key or a subscription, an effort change **keeps** the cache. On older models (and some gateways/cloud setups) each effort level has its own cache, so an effort change is a full re-read like a model swap | On current models prefer an effort change over a model change when either would do. An effort rec still costs a halt + the owner's attention — batch it into an ask you're already making |
| Subagents start with **fresh, tiny context**; the Agent tool's `model` param takes an alias — `haiku`/`sonnet`/`opus`/`fable` — not a full model ID | Delegating batch work to a cheap subagent costs nothing in the parent's cache and the cheap model never ingests the long conversation — usually beats a session downswap |
| API USD per MTok in/out: Fable 5.2 8/40, Opus 5.6 4/20, Sonnet 5.6 2/10, Haiku 5.5 0.10/0.50 (prompts ≤100k tokens; 0.50/2.50 above). Cache read ≈ 0.05× input on Opus/Sonnet. A 200k uncached re-read ≈ 1.60 USD Fable / 0.40 USD Sonnet. Subscription usage metering assumed roughly proportional | Quantifies the swap-cost tradeoffs above |

## Hard constraints: who holds the knobs
- You cannot change your own model or effort — the picker is the owner's. Pause at a phase boundary only when the next phase needs another model or effort; if it does not, start it without asking. "Pausing" means ending the phase with a clickable AskUserQuestion (in a chat the owner is watching) whose options are model+effort combos for the next phase, recommended pick first (e.g. "Sonnet / medium (Recommended)").
- Spawned task-chips (Claude Desktop app) **inherit the owner's session setting at click time** — a tier written into the chip prompt does not bind. Always state the recommended model/effort to the owner in plain text alongside the chip.
- **Picker-mismatch handling:** at the start of every phase, check the model you're actually running as (your system prompt states it) against the plan's recommendation. On mismatch, proceed with ONE plain-text notice ("running this phase on X; plan said Y — fine to continue, or switch and say go") and don't re-ask. Attribute tripwires to the *actual* model, not the planned one.
- Effort caveat: current models (Fable, Opus 4.7+, Sonnet 5+, Haiku 5.5) offer `low`/`medium`/`high`/`xhigh`/`max`; the 4.6 models have no `xhigh` (it runs as `high`). The default is `medium` on Fable 5.2, Opus 5.5+, Sonnet 5.5+ and Haiku 5.5, `xhigh` on Opus 4.7 and `high` on the others. Only recommend effort levels the owner can actually select on the model they are running.

## The flow
In a coordination/orchestrator chat, do NOT run §2–§5 inline — hand this flow to a separate session or task (e.g. a Desktop task chip) and stay available — a coordinating chat that disappears into a long loop stops answering everything else.

**Scope limit:** §3 (delegate a batch) and §5's fresh-agent verifier need the Agent tool. A subagent can spawn its own subagents up to three layers below the main conversation by default (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`; `1` turns nesting off); at the depth limit the Agent tool is withheld. If you are running as a subagent and have no Agent tool, fall back to inline execution + a script-based check (§5 first branch).

### 1. Fable-low opener (planning phase)
On Fable (low is usually enough for planning): clarify load-bearing assumptions, then produce a **phase plan written to a durable file** — named per task (e.g. `plan-<task>.md`, not a generic `PLAN.md` that collides/accretes) — containing per phase:
- what the phase does and what "done" looks like (**mechanical acceptance criteria** — the verifier and the cheap model both read this file cold)
- recommended model + effort
- a rough tool-call budget (powers the tripwires below)

Writing it to a file matters: the downswapped model and the final verifier must not depend on chat history to know what success means. After §5 passes, fold anything durable into the project's real docs (HANDOFF.md etc.) and delete the plan file, so stale scratch plans don't mislead the next session.

### 2. Downswap early
At the end of the opener — while the conversation is short and the swap is cheap — present the ask for the first execution phase. Defaults:

| Phase type | Recommendation |
|---|---|
| Planning, synthesis, architecture, ambiguous judgment | Fable low–medium |
| Complex implementation, debugging, gnarly integration | Opus high (max if correctness-critical) |
| Routine implementation, well-specified edits | Sonnet medium–high |
| Mechanical batches (renames, sweeps, per-file transforms) | don't downswap the session — delegate to Haiku/Sonnet **subagents** |
| End-of-task verification | Fable, **fresh context** (see §5) |

If the next phase's difficulty matches the current one, don't ask — continue.

### 3. Batch work goes to subagents, not session swaps
If a phase contains a parcelable batch, keep the session where it is and fan the batch out to subagents/workflows with an explicit cheap `model` param. The session model only needs to be as smart as the *coordination* requires. (`workflow-cost-discipline` owns per-agent routing detail for fan-outs — defer to it.)

### 4. Escalation tripwires (mechanical, not vibes)
A flailing model doesn't reliably know it's flailing — never rely on the executing model's self-assessment. Stop the phase and recommend escalation when any trip:
- **3 consecutive failures** of the same test/check with no new hypothesis between attempts
- **3 edit→run→same-error loops** on the same file/error with no new hypothesis AND no measurable progress toward the acceptance criteria (deliberate TDD red-to-green does NOT trip this)
- phase exceeds **~2× its planned tool-call budget** with <half the acceptance criteria met
- a verification pass rejects the same deliverable **twice**

On a trip: halt, state plainly what tripped, present the ask. **Escalate effort first, model second** — ladder: effort +1 → next model up at medium → that model high. Exception: when what failed is a made-up specific (number, name, citation, flag, config key), skip the effort rung: check that piece against a source or a tool, or send it alone to your strongest model (`sonnet-fabrication-calibration`).

**De-escalation only at phase boundaries, never mid-phase.** Escalate eagerly, de-escalate lazily (hysteresis): being stuck wastes more than an oversized model does, and mid-phase flips are where cache churn costs.

### 5. Verify the wrap — script if checkable, fresh Fable agent if it needs judgment
Branch on what the acceptance criteria require:
- **Mechanically checkable** (exact string match, file/row counts, exit codes, schema validation, diff-clean) → verify with a **script** (`grep -c`, PowerShell, a test run), not an LLM — deterministic, no hallucination risk, costs nothing.
- **Judgment** (does this read naturally, is the architecture sound, did it solve the user's intent vs. the literal spec) → the fresh Fable agent below.

Most phases have both — script the mechanical part, send only judgment to the agent.

For the judgment path: do NOT swap the long conversation back to Fable (it re-reads the *entire* conversation at Fable's rate + re-cache premium). Spawn a **Fable subagent** (Agent tool, `model: "fable"`, or `"opus"` if that is your top tier) that cold-reads only (1) the plan/acceptance-criteria file and (2) the deliverables on disk (~10k tokens vs 200k), returning pass/fail per criterion with evidence. **Require the verifier to state which model it's running as in its first line, and check it** — else verification could silently run on the cheap session model. Cold verification is also a better test (a fresh reader isn't marinated in the session's assumptions — same logic as the cold-start doc audit in `headless-instruction-selftest`).

If the verifier finds problems: emit a new mini phase-plan with a model rec per fix, repeat from §2. **Terminal exit:** after the ladder tops out (Fable high) and verification still fails, or after **3 total verify-fix cycles**, STOP and surface the failing criteria with evidence to the owner. Never loop indefinitely.

## Finding the cheapest model that reliably does a task (escalation-ladder eval)

To answer "what is the cheapest model that **reliably** does this task?" without paying for the full models × tasks × K grid, escalate one tier at a time and only on the failures. The full method, a control-flow sketch, and the step list are in **[`references/escalation-ladder-eval.md`](references/escalation-ladder-eval.md)** — read it before building one. The rules that make the verdict trustworthy:

1. **Ladder, not grid.** Wave 1 runs the cheapest model on all tasks; each later wave runs the next tier only on the previous wave's misses. Tasks no tier passes are reported as "none reliable". This assumes monotonicity (a stronger model passes what a cheaper one passes); say so in the report, and fall back to the full grid when you must prove it or rank every model.
2. **Reliability = K/K** (default K=3). Run trials **sequentially with early exit**: the first failed trial drops that model for that task. Record pass counts so 2/3 shows as borderline, not a clean fail.
3. **One cascade workflow, launched twice**, not a subagent fan-out: the savings come from per-stage `model` routing. Launch the cheapest tier alone, read its pass counts, then launch the remaining tiers on its misses (the checkpoint guardrail in `workflow-cost-discipline`).
4. **Strong-model judge, few judge calls.** The judge is the dominant cost; save on the number of calls (early exit, batched verdicts), never by using a weaker judge. Different-but-correct answers must pass, so an answer key does not make this "anchored grading" that a cheaper model can do.
5. **No answer leakage.** Solver and grader see different files; describe tasks by observable symptom, never by the fix; isolate the workspace if the answer key is reachable.
6. **State the task bar's scope** (for example, "fix given the code" does not measure "find the bug in a repo") alongside the per-task verdicts.

## Exceptions — never downswap these
Same rule as the blast-surface override in `workflow-cost-discipline`. Spend intelligence in proportion to blast surface: these always run at max intelligence however mechanical they look: **self-modification** (CLAUDE.md, skills, hooks, settings, deny list), **security-relevant changes**, and anything whose failure is expensive to unwind (wide refactors, until verified). The Ferrari always drives these.

## Quick self-check before any phase transition
1. Is the next phase's difficulty different from the current one? If not, don't ask — continue.
2. Could an effort change do what I'm about to recommend a model change for? Prefer it — batch it into an ask already being made.
3. Is the batch parcelable? Subagents, not a session swap.
4. Is the acceptance-criteria file current? The verifier reads it cold.
5. Am I actually running on the model the plan assumes? Check before attributing failures.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
