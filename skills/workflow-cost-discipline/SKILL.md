---
name: workflow-cost-discipline
description: "Model-routing, cost, and mechanism judgment for Claude Code workflows - fan-out triggered by the workflow keyword, /deep-research, ultracode, or any fan out, audit, migrate or deep research ask. Use BEFORE launching one, when picking the spawn mechanism (workflow vs background subagent vs chip vs scheduled task), and when choosing each stage's model, effort or tools. Trap - every agent inherits the session model AND effort. Not for one-off subagents or for the session's own model per phase (phase-gated-model-routing)."
---

# Workflow cost discipline

**Prime directive: never let a fan-out silently inherit the session model/effort.** Every `agent()` that omits `model` inherits the **session model**; every one on the session's model that omits `effort` inherits the **session effort**. An Opus/high session therefore spawns an all-Opus, all-high-effort fleet unless the script routes per stage. **Set `model` and `effort` explicitly on EVERY `agent()` call** — per-call `opts.effort` ('low'|'medium'|'high'|'xhigh'|'max') exists in the Workflow API (verified live 2026-07-01; recheck if the schema drops it): mechanical stages low, deep verify/judge stages high. A pure-Opus run is allowed only as a deliberate, justified choice, never the silent default.

**Efficiency is part of quality.** The usage limit gates how long you can iterate; an Opus blowout that benches you until reset yields lower total quality than an efficient run that leaves headroom. Ferrari rule: capable models are fine, but don't send the premier model to do work a cheaper one does just as well.

## First gate: is a workflow warranted at all?
Not launching an unnecessary workflow saves the whole run. ~99% of a low-output agent's cost is the context it carries, so agent-count × per-agent floor (measured mid-2026: ~20k Sonnet / ~67k Haiku; re-measure) dominates — decide the **mechanism** before the model. The docs: a workflow "can use meaningfully more tokens than working through the same task in conversation."

**Mechanism cascade (cheapest that suffices wins):**
1. Fits one context, one coherent line of work (a few files, a single coherent edit, a sequential no-fan-out job) → **do it directly** (single agent, inline). Never use a workflow to raise quality on a *single coherent artifact* — one strong agent in one context wins.
2. Parallel/isolated exploration you'll read and synthesize yourself, width × per-agent return ≲ ~10–15% of the window, one stage, no repeat → **subagents** (Agent tool; `run_in_background: true` for async). "N parallel research agents I'll synthesize myself" is this tier, not a workflow.
3. **Workflow** only if ≥1 holds: width × return would crowd the main context (or the work is too big for one window); results must pipe agent→agent without round-tripping through you; scale beyond ~10 agents (dozens–hundreds); a codified verify/panel pattern (adversarial cross-check, multi-angle drafting) is the point; the orchestration must be deterministic/rerunnable (saved as a command).

Parallelism and fresh contexts do NOT distinguish workflows from subagents — both have them. A workflow only moves orchestration into a script and keeps intermediates **out** of your context; with no tier-3 trigger it is net-new spend (same fan-out cost plus a re-bought synthesis step). Under standing **ultracode** the skip-bar rises to *trivial or already-verified* (see Spend modes).

**Other spawn mechanisms.** A `spawn_task` chip (Desktop only) or a separate owner-run chat has **no memory of this chat** — the prompt must be self-contained and it reports back only via a shared file; a scheduled task (`notifyOnCompletion: true`) suits recurring or deferred work. The native `Task*` list and experimental Agent Teams are **not** cross-session channels; durable cross-chat state belongs in a file. **Byproduct-first:** before commissioning recon, check whether a planned or in-flight chat already opens those files and fold a one-line logging instruction into its pointer instead (gate it per-workstream, never in a dual-use tool). Full map and caveats: [`references/mechanisms-and-guardrails.md`](references/mechanisms-and-guardrails.md#spawn-mechanism-map-the-five-spin-off-types-and-what-each-costs-you) — read it before using a mechanism you haven't used.

**Never hold a live turn open on a blocking wait** for any of these (`TaskOutput block:true`, long polls): the owner's messages queue unseen until it returns. End the turn; the completion notification re-wakes you. **Not if you are a subagent yourself:** your final message is the whole result you hand back, so run your own children in the foreground, or have all their results, before you end.

## Right-size every agent's model (the main job)
Name the model on every call: **`sonnet` for most stages**, **up** to `opus` only where thinking matters, **down** to `haiku` for high-volume mechanical work. The session's own model and effort are the owner's controls: if they are higher than the coordination needs, recommend `/model sonnet` or a lower `/effort` in the launch-gate options.

| Model | Use for |
|---|---|
| **Haiku** | Genuinely mechanical, well-bounded, clear-correct-answer work: function mapping, file discovery, grep/extraction, format transforms, collation. Now far cheaper per token than Sonnet (price notes in the reference file); its limit is quality, not price. |
| **Sonnet** | **Default workhorse:** code reading/understanding, applying a defined change, routine per-file analysis/review. When torn between Haiku and Opus, pick Sonnet. |
| **Opus** | Real reasoning / quality-critical: final synthesis, adversarial verification of findings, hard architectural judgment — where a mistake propagates or quality is the whole point. |

**Route by failure DETECTABILITY and correction cost, not by tier.** Ask **what happens if the agent is wrong and nobody notices.** Work behind a real verifier — a passing gate, a selftest, a measured dB, a diff that must match — routes DOWN safely, because a wrong answer surfaces. Work with no mechanical verifier — taste, register, prose, anything only the owner can settle — does NOT route down, at any effort. Routing down also assumes a net under it: if a stage's output is final and won't be Opus-verified, or an early wrong turn is expensive to *unwind*, use the stronger model there.

**Minimize Opus's footprint:**
- **Anchored grading is NOT an Opus job.** With an objective anchor (ground-truth answer, spec, test result) the comparison is bounded → Sonnet (sometimes Haiku). Opus verification is for *unanchored* judgment: "is this finding real?" with no answer key, or a reference fix where a different-but-correct answer must also pass.
- **One Opus stage, not Opus-by-default.** Most workflows need Opus in at most one place; justify each extra one.
- **Don't carpet with Haiku either** — too-dumb agents produce garbage that needs cleanup (a false economy). Target: dramatic cost cut with no change to output quality.

**A gnarly issue is a targeted subagent, not more inline turns** — grinding inline costs more and goes dark on the owner while they may be waiting.

**`Explore` is a tool restriction, not a free Haiku route:** it runs on the parent's model. For a cheap discovery stage set `model: 'haiku'` explicitly. Prefer Anthropic's built-in agent types over hand-rolled ones (calibration risk).

**Blast-surface override (hard rule) — self-mod gets the Ferrari.** For security-relevant changes, edits to global rules/config/systems, or any self-modification (`~/.claude/CLAUDE.md`, skills, hooks, `settings.json`, the deny list): route **UP** — strongest model, deeper review, an independent adversarial pass (never a self-review). This is THE exception to the Ferrari rule: spend intelligence in proportion to blast surface.

## Spend modes and the launch gate
**Cycle-timing is the signal:** early in the weekly cycle → **conserve** (burning early leaves you rationing for the rest of the week); late with surplus still unspent → **burn** (the unused % evaporates at reset). E.g. ~16 h left + ~66% unspent = a clear burn window.
- **Conserve** (default when unstated): aggressive-but-sensible routing, smaller fan-out, a `+Nk` budget, Sonnet session model.
- **Burn:** "more" means more *verification / independent perspectives / deeper Opus synthesis* — NOT the same mechanical work done expensively. Never fire ~100 Opus agents at trivial tasks.
- **Ultracode** = a standing burn signal and the owner's opt-in to launch: it overrides the conserve default and raises the First-gate skip-bar, but mechanical stages are still right-sized down and `opts.effort` is still set per call.

**The launch gate:** ultracode **OFF** → any non-trivial run (many agents / lots of Opus / broad scope) needs the owner's pick first: present 2-3 costed options (Quick pre-flight step 5) and wait. Ultracode **ON** → do not re-ask; launch and say in one line what you launched and its rough cost (agent count + model mix + rough tokens). That line is information, not a gate. ON means a system message says so; the keyword `ultracode` in one prompt opts only that task into a workflow, so treat it as OFF and present the options.

## Hard guardrails
- **Never silently launch a large all-Opus fan-out.** Route down or surface it first.
- **Effort is the lever that dominated a measured 6.6M-token incident.** Never run a broad finder/mapper fan-out at xhigh. Backstop if any call omits `effort` (or the schema ever drops it): **ask the owner to drop the session effort to the cheapest stage's level (≤ medium) before a wide fan-out** (agents on another model ignore it: set their `effort` per call). A custom agent's `effort:` frontmatter also pins it.
- **Right-size TOOLS, not just models.** A workflow's default subagent carries the FULL kit (Write/Edit/Bash/WebFetch/WebSearch/all MCP). Pin any stage that only reads local files (read / synthesize / verify / critique) to a minimal-tools `agentType`, so a **prompt-injection from the untrusted input it reads** can't write, shell out, or hit the network. `Explore` keeps Bash and MCP, so it is not a lockdown; use a custom type such as `~/.claude/agents/readonly-worker.md` (frontmatter `name: readonly-worker`, a `description:`, `tools: Read, Grep, Glob`; not shipped with this pack), which works in the same session you write it.
- **Several agents on ONE structured file: state the write MECHANISM, not just the key list** — a whole-file rewrite (`json.load` + `json.dump`) clobbers other agents' string edits even when everyone honours their key boundary. (1) Tell each agent *edit in place, preserve the rest byte-for-byte* or *you may rewrite the whole file, and say so in your return*; (2) a whole-file rewrite is a reportable event; (3) never string-match a shared file without counting occurrences first — require exactly one, refuse on 0 or >1; (4) re-read immediately before editing if anyone has touched it; (5) **prefer serialising edits to one file over parallelising them.**
- **`+Nk` budget counts OUTPUT tokens only** — a real throw-stop on thinking/xhigh runs, loose on low-output mechanical fan-outs. Pair it with agent-count × per-agent-context × model-price.
- **Bound cost structurally:** `args` can silently fail to reach the script. Default the script to a no-cost dry run requiring an explicit `args?.execute === true` (or hardcode a cheap default), so a dropped arg yields a harmless dry run, not a surprise bill.
- **Bake in verification** for anything that generates findings (an independent cross-check / vote stage) — workflows surface hallucinated "findings" without it.
- **Scope first on big targets** — calibrate on one subdirectory before pointing at a whole codebase.
- **Staged/escalation workflows: checkpoint after the cheap wave; don't auto-run all tiers.** Launch the cheapest wave alone and *look* — it often answers the headline outright.
- **Runtime limits** (16 concurrent agents by default, 1,000 `agent()` calls per run, 4,096 items per `parallel()`/`pipeline()`; `workflowSizeGuideline` and the >25-agent / >1.5M-token `Large workflow` warning are advisory, not caps) — details in the reference file.

Receipts and the long form of each guardrail: **[`references/mechanisms-and-guardrails.md`](references/mechanisms-and-guardrails.md)**. Token accounting (per-agent context sizes, cache sharing across a fan-out, `budget.spent()` unreliability, the `args`-not-array gotcha, a cheap measurement recipe): **[`references/empirical-findings.md`](references/empirical-findings.md)** — read it before any new cost probe or to justify a routing number. Version-sensitive behavior (Desktop approval cards, subagent model- and effort-resolution order, the ultracode toggle, resuming a run whose background runner died from `/workflows`, 1M-context terms): **[`references/environment-notes.md`](references/environment-notes.md)** — read it before a large or long run, or when a run behaves unexpectedly.

## After the run: persist the result
A workflow's output lands only in an **ephemeral** temp file that gets reaped, and scripts have no filesystem access. **Saving it is a main-loop duty: when a workflow completes, save its meaningful output to a durable home before the turn ends** — a project doc for reference material, a memory file for a decision/pointer, a handoff artifact if it feeds another chat (choices in the reference file).

## Quick pre-flight
0. **Which mechanism?** (First gate) — tier 1, one line of work in one context: do it directly and skip the rest. A subagent fan-out or a workflow: steps 1-6 apply. (Ultracode raises this bar.)
1. **Mode?** Conserve unless the owner said burn or ultracode is on. Don't ask separately: a plausible burn is the thorough option in step 5.
2. **Right-size models and effort** per stage; Sonnet session model unless Opus is warranted; minimal tools for read-only stages.
3. **Estimate** agent count + model mix. For big/conserve runs suggest a `+Nk` budget in step 5: the owner types it in their prompt (e.g. `+300k`), you cannot set it, and the script reads it as `budget.total` (null if none).
4. **Verify** — include a cross-check stage if the workflow produces findings.
5. **Launch gate.** Ultracode OFF and the run non-trivial → **present 2-3 costed options and WAIT for the owner's pick** (lean / standard / thorough, each with agent count + model mix + rough token cost, as a clickable `AskUserQuestion`, recommended first). Ultracode ON → state the chosen plan and its rough cost in one line, then launch.
6. **Plan the result's home** (see *After the run*).

## Related
- Canonical docs: https://code.claude.com/docs/en/workflows and https://code.claude.com/docs/en/costs

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
