# workflow-cost-discipline — mechanisms and guardrail details

The long form behind the short rules in [`../SKILL.md`](../SKILL.md): the full spawn-mechanism map, the worked reasoning and receipts behind each hard guardrail, and the runtime caps. Read it when picking between spawn mechanisms you have not used before, when coordinating several agents on one file, or when a guardrail's one-liner in SKILL.md is not enough to decide. Numbers were measured on one setup in mid-2026; the token accounting behind them is in [`empirical-findings.md`](empirical-findings.md).

## Spawn-mechanism map (the five spin-off types, and what each costs you)

The cascade in SKILL.md picks between the two you launch yourself; this is the full set, including the ones a chat cannot spawn.

- **Dynamic WORKFLOW** (`Workflow` tool) — fans out subagents and returns synthesized results here automatically. **Non-blocking:** returns a task id at once, runs in the background, fires a `<task-notification>` on completion, so you stay available to the owner. Use only when the first gate clears.
- **Background subagent** (`Agent`, `run_in_background: true`) — same async auto-notify for one delegated job, or a small parallel fan-out you read and synthesize yourself. Works in auto mode; **its final text IS the result**, so no shared file is needed for anything you can spawn this way. Default workhorse — use it instead of asking the owner to open a chat tab themselves.
- **`spawn_task` CHIP** (`mcp__ccd_session__spawn_task`, Claude Desktop app only) — a SEPARATE session behind a chip the owner clicks, with **no memory of this chat**: the prompt must be fully self-contained. Reports back only via a shared file.
- **Scheduled task** (`notifyOnCompletion: true`) — recurring or deferred work; every run is fresh and self-contained, and notifies this session on completion.
- **A genuinely separate project chat** the owner runs themselves — reports back only via a shared file.

**Not cross-session channels — don't mistake these for one.** The native `Task*` list (`TaskCreate`/`TaskList`) is **per-session** working memory, shared only inside an active experimental *Agent Team*; it is not a free cross-chat bus, so durable cross-chat or cross-device state still belongs in a file (or a notes tool you already use). **Agent Teams** (shared task list + inter-agent mailbox) is experimental and off by default — its split-pane mode needs tmux/iTerm, unavailable on the Windows desktop app; in-process works anywhere but is still experimental. Neither is stable enough to build on; background subagents plus a shared file are the stable equivalent. Revisit when it leaves experimental.

**Byproduct-first, worked out.** Before commissioning recon, ask whether a planned or in-flight execution chat already opens those same files, inboxes, or pages; if so, fold a one-line instruction into THAT chat's scoped pointer ("while you have these open, also log per-episode state to <the shared md>") and consume the result. Gate that per-workstream — never bake it into a dual-use tool, which would fire wrongly on the tool's other uses.

## Model-tier price notes

- **Haiku price check:** Haiku 5.5 lists at ~1/20 of Sonnet 5.6's per-token price (prompts ≤100k tokens; 5× more above that), so it is now clearly cheaper per agent even if it carries more context. The older measured caveat (Haiku carried ~3.4× Sonnet's context when it was priced at ~1/3 of Sonnet) no longer cancels the price edge; re-measure on your setup before quoting either number. The limit on Haiku is quality, not price.
- **Explore and models:** the built-in `agentType:'Explore'` runs on the parent conversation's model (when the parent is Fable on a subscription, Console account or gateway, it runs on the `opus` model instead). It is no longer pinned to Haiku. For a cheap discovery stage, set `model: 'haiku'` on the call explicitly, or define your own agent named `Explore` with `model: haiku` to override the built-in.

## Receipts behind the routing rules

- **Detectability over tier:** under-using cheap agents and under-using Opus for feedback are the same error seen from two sides. Receipt: every mechanical gate passed a generated artifact; one Opus reviewer asked the unanchored question and found four defects those gates had all passed.
- **Subagents vs workflow (2026-05-31, n=1):** same 3-agent task — fan-out $0.57 vs workflow $0.60 + a $1.96 Opus synthesis the fan-out did inline for ~free; quality tied. The workflow's flat-context property earns its premium only past a ~10–15% window deposit.
- **Effort inheritance:** a bug-hunt workflow launched from an Opus-**high** session fanned 82 agents at high effort → **~6.6M tokens** before it was killed. Thinking is output-billed, so a high/xhigh/ultracode session fans the WHOLE tree (finders, mappers, every cheap stage) out at that depth.
- **Tools:** a workflow that mined external chat messages ran with the full kit exposed until it was pinned to a read-only type.
- **`args` dropped:** a background `scriptPath` launch ignored `args` and ran the full ~1.5M-token pilot instead of the intended ~8-call subset (observed once).
- **Auto-escalation:** an auto-escalation spent ~12 extra agents surfacing only a judge-strictness artifact that changed no recommendation. The cheap first wave often answers the headline outright (e.g. "Haiku 3/3 on 7/8" settles "is Haiku enough?"); an auto-cascade can't tell real signal from an eval/judge artifact, but you can.

## Several agents on ONE structured file

A semantic boundary ("you own `lines`, they own `control`") does NOT compose with a whole-file write — `json.load` + `json.dump` rewrites every byte, changing formatting and key order that another agent is string-matching against. Every agent can honour its boundary and they still clobber each other. Measured: a reformat silently turned another agent's exact-string edit into a no-op; it failed safely only because that replace verified before writing. The five rules in SKILL.md (state the write mechanism, report whole-file rewrites, count occurrences before a string-match, re-read before editing, prefer serialising) come from this. Concurrency pays across *different* files; on one file the coordination cost has repeatedly exceeded the gain.

## Custom agent defs and effort pins

A custom agent's `effort:` frontmatter also pins effort. Claude Code now watches `~/.claude/agents/` and `.claude/agents/` and picks up a new or edited def within seconds, so a def written mid-session resolves on the next delegation. The old "def created mid-session is not found" failure was observed on mid-2026 builds; if a call still reports the `agentType` as not found, check that the file has both `name` and `description` (without them it is skipped with no visible error), then restart.

For a hard write+network lockdown that still honors per-stage `opts.model`/`opts.effort`, use a custom minimal-tools type — e.g. create **`~/.claude/agents/readonly-worker.md`** (`name`, `description`, `tools: Read, Grep, Glob`, no model/effort pinned; not shipped with this pack) as your reusable default. Built-in `Explore` blocks Edit/Write/NotebookEdit but KEEPS Bash and MCP tools, so it is not a lockdown.

## Runtime caps and the size guideline (lookup)

- **Caps:** up to 16 concurrent agents by default (fewer on a machine or container with fewer CPUs; `CLAUDE_CODE_WORKFLOW_MAX_CONCURRENT_AGENTS` sets 1–256), 1,000 `agent()` calls per run, ≤4,096 items per single `parallel()`/`pipeline()` call. Runs are background batch jobs that stop when the script finishes (or is stopped) — not daemons.
- **Size guideline and the `Large workflow` warning.** The `workflowSizeGuideline` setting (`small` <5, `medium` <10 (default; `small` on Pro), `large` <50, `unrestricted`) is advice Claude follows when writing the script, not a cap. A run that schedules >25 agents or projects >1.5M tokens shows an advisory `Large workflow` warning in the task panel; it does not pause the run, and ultracode suppresses it.
- **`+Nk` budget:** a real throw-stop (spawns throw once hit), but counts OUTPUT tokens only — binds tightly on thinking/xhigh/ultracode runs, loosely on low-output mechanical fan-outs (input-dominated cost sails past the cap).

## After the run: where the output lives

The harness writes a workflow's synthesized output only to an **ephemeral** temp file (`…\Temp\claude\…\tasks\<id>.output`) that gets reaped, and scripts have no filesystem access — so a workflow cannot save its own result. Choose the durable home by what the result IS — a version-controlled project doc (indexed in that project's CLAUDE.md) for reference material; a memory file for a concise decision/pointer; a handoff artifact if it feeds another chat. In a worktree, a repo doc is branch-only until fast-forwarded.
