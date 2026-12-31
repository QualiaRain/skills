---
name: workflow-cost-discipline
description: "Model-routing, cost, and mechanism judgment for Claude Code workflows - fan-out triggered by the workflow keyword, /deep-research, ultracode, or any fan out, audit, migrate or deep research ask. Use BEFORE launching one, when picking the spawn mechanism (workflow vs background subagent vs chip vs scheduled task), and when choosing each stage's model, effort or tools. Trap - every agent inherits the session model AND effort. Not for one-off subagents or for the session's own model per phase (phase-gated-model-routing)."
---

# Workflow cost discipline

**Prime directive: never let a fan-out silently inherit the session model/effort.** Every `agent()` that doesn't set `model` inherits the **session model**; every agent that doesn't set `effort` inherits the **session effort**. So an Opus/high session spawns an all-Opus, all-high-effort fleet unless the script routes per stage. Per-call `opts.effort` ('low'|'medium'|'high'|'xhigh'|'max') exists in the Workflow API (verified live 2026-07-01; recheck if the Workflow tool schema drops it) — **set `effort` explicitly on EVERY `agent()` call** (mechanical stages low, deep verify/judge stages high), exactly as you already route `model`. A pure-Opus run is allowed only as a deliberate, justified choice, never the silent default.

**Efficiency is part of quality.** The usage limit gates how long you can iterate; an Opus blowout that benches you until reset yields lower total quality than an efficient run that leaves headroom. Ferrari rule: capable models are fine, but don't send the premier model to do work a cheaper one does just as well.

## First gate: is a workflow warranted at all?
Not launching an unnecessary workflow saves the whole run. ~99% of a low-output agent's cost is the context it carries, so agent-count × per-agent floor (measured mid-2026: ~20k Sonnet / ~67k Haiku; re-measure) dominates — decide the **mechanism** before the model.

Reach for a workflow only when ≥1 holds:
- More agents than one conversation can coordinate (dozens–hundreds).
- Work too big for one context window (intermediates would blow the context).
- A repeatable quality pattern IS the point (adversarial cross-check, multi-angle drafting), codified to run the same way each time.
- The orchestration itself must be rerunnable (saved as a command).

Otherwise **do it directly** — a few files, a single coherent edit, a sequential no-fan-out job. The docs: a workflow "can use meaningfully more tokens than working through the same task in conversation." Never use one to raise quality on a *single coherent artifact* (one strong agent in one context wins). (Under standing **ultracode**, the skip-bar rises to *trivial or already-verified* — see Spend modes.)

## Mechanism cascade (cheapest that suffices wins)
1. Fits one context, one coherent line of work → **single agent** (inline).
2. Parallel/isolated exploration you'll read & synthesize yourself, width × per-agent return ≲ ~10–15% of the window, one stage, no repeat → **subagents** (Agent tool).
3. Only if ≥1 holds → **workflow**: width × return would crowd the main context; results must pipe agent→agent without round-tripping through you; scale beyond ~10 agents; a codified verify/panel pattern is the point; orchestration must be deterministic/rerunnable.

Parallelism and fresh contexts do NOT distinguish workflows from subagents — both have those. The only difference: a workflow moves orchestration into a script and keeps intermediates **out** of your context. "N parallel research agents I'll synthesize myself" = **subagents**, not a workflow. If no tier-3 trigger fires, a workflow is net-new spend (identical fan-out cost + a re-bought synthesis step). *(Receipt, 2026-05-31, n=1: same 3-agent task — fan-out $0.57 vs workflow $0.60 + a $1.96 Opus synthesis the fan-out did inline for ~free; quality tied. The workflow's flat-context property earns its premium only past a ~10–15% window deposit.)*

### Spawn-mechanism map (the five spin-off types, and what each costs you)
The cascade above picks between the two you launch yourself; this is the full set, including the ones a chat cannot spawn.

- **Dynamic WORKFLOW** (`Workflow` tool) — fans out subagents and returns synthesized results here automatically. **Non-blocking:** returns a task id at once, runs in the background, fires a `<task-notification>` on completion, so you stay available to the owner. Use only when the first gate clears.
- **Background subagent** (`Agent`, `run_in_background: true`) — same async auto-notify for one delegated job, or a small parallel fan-out you read and synthesize yourself. Works in auto mode; **its final text IS the result**, so no shared file is needed for anything you can spawn this way. Default workhorse — use it instead of asking the owner to open a chat tab themselves.
- **`spawn_task` CHIP** (`mcp__ccd_session__spawn_task`, Claude Desktop app only) — a SEPARATE session behind a chip the owner clicks, with **no memory of this chat**: the prompt must be fully self-contained. Reports back only via a shared file.
- **Scheduled task** (`notifyOnCompletion: true`) — recurring or deferred work; every run is fresh and self-contained, and notifies this session on completion.
- **A genuinely separate project chat** the owner runs themselves — reports back only via a shared file.

**Never hold a live turn open on a blocking wait** for any of these (`TaskOutput block:true`, long polls): the owner's messages queue unseen until it returns. End the turn; the completion notification re-wakes you.

**Not cross-session channels — don't mistake these for one.** The native `Task*` list (`TaskCreate`/`TaskList`) is **per-session** working memory, shared only inside an active experimental *Agent Team*; it is not a free cross-chat bus, so durable cross-chat or cross-device state still belongs in a file (or a notes tool you already use). **Agent Teams** (shared task list + inter-agent mailbox) is experimental and off by default — its split-pane mode needs tmux/iTerm, unavailable on the Windows desktop app; in-process works anywhere but is still experimental. Neither is stable enough to build on; background subagents plus a shared file are the stable equivalent. Revisit when it leaves experimental.

**Byproduct-first — the cheapest delegation is no new work.** Before commissioning recon, ask whether a planned or in-flight execution chat already opens those same files, inboxes, or pages; if so, fold a one-line instruction into THAT chat's scoped pointer ("while you have these open, also log per-episode state to <the shared md>") and consume the result. Gate that per-workstream — never bake it into a dual-use tool, which would fire wrongly on the tool's other uses.

## Right-size every agent's model (the main job)
Set the **session model to Sonnet**, then *inherit* for most stages and override **up** to Opus only where thinking matters (or **down** to Haiku for rare high-volume mechanical work). This honors Anthropic's "omit `model`, inherit" default while fitting a metered budget.

| Model | Use for |
|---|---|
| **Haiku** | Genuinely mechanical, well-bounded, clear-correct-answer work: function mapping, file discovery, grep/extraction, format transforms, collation. **Price check first:** Haiku 5.5 lists at ~1/20 of Sonnet 5.6's per-token price (prompts ≤100k tokens; 5× more above that), so it is now clearly cheaper per agent even if it carries more context. The older measured caveat (Haiku carried ~3.4× Sonnet's context when it was priced at ~1/3 of Sonnet) no longer cancels the price edge; re-measure on your setup before quoting either number. The limit on Haiku is quality, not price: see "Don't carpet with Haiku" below. |
| **Sonnet** | **Default workhorse:** code reading/understanding, applying a defined change, routine per-file analysis/review. When torn between Haiku and Opus, pick Sonnet. |
| **Opus** | Real reasoning / quality-critical: final synthesis, adversarial verification of findings, hard architectural judgment — where a mistake propagates or quality is the whole point. |

**Route by failure DETECTABILITY and correction cost, not by tier.** Under-using cheap agents and under-using Opus for feedback are the same error seen from two sides. The question is not how hard the work looks, it is **what happens if the agent is wrong and nobody notices.** Work behind a real verifier — a passing gate, a selftest, a measured dB, a diff that must match — routes DOWN safely, because a wrong answer surfaces. Work with no mechanical verifier — taste, register, prose, "does this feel like the thing it depicts", anything only the owner can settle — does NOT route down, at any effort. Receipt: every mechanical gate passed a generated artifact; one Opus reviewer asked the unanchored question and found four defects those gates had all passed.

**A gnarly issue is a targeted subagent, not more inline turns** — wrestling with it inline for too long costs more than handing it to a focused subagent. Grinding inline also goes dark on the owner while they may be waiting.

**Minimize Opus's footprint:**
- **Anchored grading is NOT an Opus job.** When the verifier has an objective anchor (ground-truth answer, reference fix, spec, test result), the comparison is bounded → Sonnet (sometimes Haiku). "Spend Opus on verification" applies only to *unanchored* judgment ("is this finding real?" with no answer key).
- **One Opus stage, not Opus-by-default.** Most workflows need Opus in at most one place. If more than one stage is Opus, justify each.
- **Don't carpet with Haiku either** — too-dumb agents produce garbage that needs cleanup (a false economy). Target: dramatic cost cut with no change to output quality.

**Explore is a tool restriction, not a free Haiku route.** The built-in `agentType:'Explore'` (file discovery / code search; no Edit, Write or NotebookEdit) runs on the parent conversation's model (when the parent is Fable on a subscription, Console account or gateway, it runs on the `opus` model instead). It is no longer pinned to Haiku. For a cheap discovery stage, set `model: 'haiku'` on the call explicitly, or define your own agent named `Explore` with `model: haiku` to override the built-in. Prefer Anthropic's built-in agent types over hand-rolled custom ones (calibration risk).

**Routing down assumes a net under it** — a downstream Opus pass that double-checks the cheaper agents. If a stage's output is final and won't be Opus-verified, use the stronger model there; prefer Opus where an early wrong turn is expensive to *unwind* rather than a cheap after-the-fact tweak.

**Blast-surface override (hard rule) — self-mod gets the Ferrari.** For security-relevant changes, edits to global rules/config/systems, or any self-modification (`~/.claude/CLAUDE.md`, skills, hooks, `settings.json`, the deny list): route **UP** — strongest model, deeper review, an independent adversarial pass (never a self-review). This is THE exception to the Ferrari rule: spend intelligence in proportion to blast surface.

## Spend modes (read the room)
**Cycle-timing is the signal:** early in the weekly cycle → **conserve** (burning early leaves you rationing tokens for the rest of the week); late with surplus still unspent → **burn** (use-it-or-lose-it; the unused % evaporates at reset). E.g. ~16 h left + ~66% unspent = a clear burn window.
- **Conserve** (default when unstated): aggressive-but-sensible routing, smaller fan-out, set a `+Nk` budget, Sonnet session model.
- **Burn:** "more" means more *verification / independent perspectives / deeper Opus synthesis* — NOT the same mechanical work done expensively. Never fire ~100 Opus agents at trivial tasks.
- **Ultracode = standing burn signal** (overrides the conserve default): at the First gate, raise the skip-bar to *trivial or already-verified*; still right-size mechanical stages down.
- **Ultracode on = opt-in to launch.** Turning ultracode on for the session is the owner's deliberate approval for workflows, so do not re-ask whether to run one — **launch it, and say in one line what you launched and its rough cost** (agent count + model mix + rough tokens). Everything below still binds: right-size the models and set `opts.effort` per call.

**The launch gate, in one place:** with ultracode **OFF**, any non-trivial run (many agents / lots of Opus / broad scope) needs the owner's pick first — present 2-3 costed options (see Quick pre-flight step 5) and wait. With ultracode **ON**, state the plan and cost in one line and go — that line is information, not a gate.

## Hard guardrails
- **Never silently launch a large all-Opus fan-out.** Route down or surface it first.
- **Several agents on ONE structured file: state the write MECHANISM, not just the key list.** A semantic boundary ("you own `lines`, they own `control`") does NOT compose with a whole-file write — `json.load` + `json.dump` rewrites every byte, changing formatting and key order that another agent is string-matching against. Every agent can honour its boundary and they still clobber each other. Measured: a reformat silently turned another agent's exact-string edit into a no-op; it failed safely only because that replace verified before writing. So — (1) tell each agent either *edit in place, preserve the rest byte-for-byte* or *you may rewrite the whole file, and say so in your return*; (2) **a whole-file rewrite is a reportable event** — downstream string edits will fail against it, so the subagent must say it did one; (3) never string-match a shared file without counting occurrences first — require exactly one, refuse on 0 or >1; (4) re-read the file immediately before editing if anyone has touched it since your last read; (5) **prefer serialising edits to one shared file over parallelising them** — concurrency pays across *different* files; on one file the coordination cost has repeatedly exceeded the gain.
- **Effort inherits the session on every `agent()` that omits it — the lever that dominated a measured 6.6M-token incident.** A high/xhigh/ultracode session fans the WHOLE tree out at that depth (finders, mappers, every cheap stage), and thinking is **output-billed**. Primary control: **per-call `opts.effort`** ('low'…'max'; in the live Workflow schema, verified 2026-07-01) — set it explicitly on EVERY `agent()` call, never run a broad finder/mapper fan-out at xhigh. Backstop when any call omits it (or if the schema ever drops the param): **DROP the session effort to the cheapest stage's level (≤ medium) before a wide fan-out.** (A custom agent's `effort:` frontmatter also pins it. Claude Code now watches `~/.claude/agents/` and `.claude/agents/` and picks up a new or edited def within seconds, so a def written mid-session resolves on the next delegation. The old "def created mid-session is not found" failure was observed on mid-2026 builds; if a call still reports the `agentType` as not found, restart before relying on it.) Receipt: a bug-hunt workflow launched from an Opus-**high** session fanned 82 agents at high effort → **~6.6M tokens** before it was killed.
- **Right-size TOOLS, not just models.** A workflow's default subagent carries the FULL kit (Write/Edit/Bash/WebFetch/WebSearch/all MCP). Pin any stage whose only real need is reading local files (read / synthesize / verify / critique) to a minimal-tools `agentType`, so a **prompt-injection from the untrusted input it reads** can't write, shell out, or hit the network. Built-in `Explore` blocks Edit/Write/NotebookEdit but KEEPS Bash and MCP tools (and runs on the parent's model, not Haiku); for a hard write+network lockdown that still honors per-stage `opts.model`/`opts.effort`, use a custom minimal-tools type — e.g. create **`~/.claude/agents/readonly-worker.md`** (`tools: Read, Grep, Glob`, no model/effort pinned; not shipped with this pack) as your reusable default. Defs in `~/.claude/agents/` are picked up mid-session (see the effort-pin note above), so you can author it and use it in the same session. Receipt: a workflow that mined external chat messages ran with the full kit exposed until it was pinned to a read-only type.
- **`+Nk` budget = a real throw-stop (spawns throw once hit), but counts OUTPUT tokens only** — binds tightly on thinking/xhigh/ultracode runs, loosely on low-output mechanical fan-outs (input-dominated cost sails past the cap). Pair it with agent-count × per-agent-context × model-price; don't lean on `+Nk` alone for mechanical fan-outs.
- **Get the launch gate right (Spend modes), and bound cost structurally.** `args` can silently fail to reach the script (observed once: a background `scriptPath` launch ignored `args` and ran the full ~1.5M-token pilot instead of the intended ~8-call subset). Default the script to a no-cost dry run requiring an explicit `args.execute === true` (or hardcode a cheap default), so a dropped arg yields a harmless dry run, not a surprise bill.
- **Bake in verification** for anything that generates findings (an independent cross-check / vote stage) — workflows surface hallucinated "findings" without it.
- **Scope first on big targets** — calibrate on one subdirectory before pointing at a whole codebase.
- **Staged/escalation workflows: checkpoint after the cheap wave; don't auto-run all tiers.** Launch the first/cheapest wave alone and *look* — it often answers the headline outright (e.g. "Haiku 3/3 on 7/8" settles "is Haiku enough?"); an auto-cascade can't tell real signal from an eval/judge artifact, but you can. (Observed: an auto-escalation spent ~12 extra agents surfacing only a judge-strictness artifact that changed no recommendation.)
- **Caps:** up to 16 concurrent agents by default (fewer on a machine or container with fewer CPUs; `CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS` sets 1–256), 1,000 `agent()` calls per run, ≤4,096 items per single `parallel()`/`pipeline()` call. Runs are background batch jobs that stop when the script finishes (or is stopped) — not daemons.
- **Size guideline and the `Large workflow` warning.** The `workflowSizeGuideline` setting (`small` <5, `medium` <10 (default; `small` on Pro), `large` <50, `unrestricted`) is advice Claude follows when writing the script, not a cap. A run that schedules >25 agents or projects >1.5M tokens shows an advisory `Large workflow` warning in the task panel; it does not pause the run, and ultracode suppresses it.

## Environment notes
Version-sensitive details live in **[`references/environment-notes.md`](references/environment-notes.md)**: Desktop approval cards and cost warnings, the subagent model-resolution order (`CLAUDE_CODE_SUBAGENT_MODEL` is only a fallback unless forced), ultracode as a separate toggle, recovering a run whose background runner died (resume it from `/workflows`), and 1M-context terms. Read it before a large or long run, or when a run behaves unexpectedly.

### Empirical findings (receipts)
Detailed token accounting — per-agent context sizes, same-model cache-sharing across the concurrency cap, the Haiku MCP eager-load, `budget.spent()` unreliability, `pipeline()` cache reuse, the `args`-not-array gotcha, the cheap measurement recipe — lives in **[`references/empirical-findings.md`](references/empirical-findings.md)**; read it before any new cost probe or to justify a routing number. Actionable one-liners (already used inline above): Haiku carried **~3.4× Sonnet's** per-agent context in mid-2026 (MCP eager-load on the Haiku of that time; at Haiku 5.5's price this no longer cancels its price edge — recheck); **~99%** of a low-output agent's cost is context; same-model agents shared cache only *past* the ~16-agent concurrency wave in the mid-2026 measurement — current runtimes hold matching agents up to 5 s until the first one's response starts, so the first wave now shares the prefix too (match = same model, effort, agent type, tools, schema and cwd; see the reference file); `+Nk` counts **output** tokens only.

## After the run: persist the result
The harness writes a workflow's synthesized output only to an **ephemeral** temp file (`…\Temp\claude\…\tasks\<id>.output`) that gets reaped, and scripts have no filesystem access — so a workflow cannot save its own result. **Saving it is a main-loop duty: when a workflow completes, save its meaningful output to a durable home before the turn ends**. Choose the home by what the result IS — a version-controlled project doc (indexed in that project's CLAUDE.md) for reference material; a memory file for a concise decision/pointer; a handoff artifact if it feeds another chat. In a worktree, a repo doc is branch-only until fast-forwarded.

## Quick pre-flight
0. **Workflow at all?** (First gate) — if it fits one context and one conversation can coordinate it, do it directly and skip the rest. (Ultracode inverts this.)
1. **Mode?** Conserve (default) or burn — ask in one line if unclear and the run is non-trivial.
2. **Right-size models** per stage; Sonnet session model unless Opus is warranted.
3. **Estimate** agent count + model mix; add a `+Nk` budget for big/conserve runs.
4. **Verify** — include a cross-check stage if the workflow produces findings.
5. **Launch gate.** Ultracode OFF → **present 2-3 costed options and WAIT for the owner's pick** (lean / standard / thorough, each with agent count + model mix + rough token cost, as a clickable `AskUserQuestion`, recommended first), so the owner chooses the structure *and* knows the cost before any spend. Ultracode ON → state the chosen plan and its rough cost in one line, then launch.
6. **Plan the result's home** (see *After the run*).

## Related
- Empirical receipts: `references/empirical-findings.md` (includes a cheap measurement recipe to re-check the numbers on your setup).
- Environment notes: `references/environment-notes.md`.
- Canonical docs: https://code.claude.com/docs/en/workflows and https://code.claude.com/docs/en/costs

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
