---
name: token-efficiency-sweep
description: Measure and cut what a session or a scheduled routine re-bills on EVERY turn. Use whenever the ask is token efficiency, cost per turn, cutting spend, "why is this chat/routine so expensive", shrinking CLAUDE.md or the skill listing, or a routine costing too much - and append what you learned before the chat closes. Not for model choice (phase-gated-model-routing), fan-out cost (workflow-cost-discipline) or writing the hook that replaces a rule (hook-engineering).
---

# Token-efficiency sweep

This skill accumulates. Every session that uses it adds what it measured to the findings ledger (`references/findings-ledger.md`), so the next session starts from a number instead of a guess. If you finish a sweep and write nothing back, the skill got worse, not better.

## The one thing to understand first

**Cost is not the length of what you write. It is the resident context, re-billed on every API call.**

```
session cost  ~=  api_calls  x  resident_context_per_call
```

Every always-on surface is paid again on every call. A 3,000-char rule in a file that loads every turn costs ~750 tokens x 40 calls = 30k tokens in one session, and again in the next one. That is why a small standing cut beats a large one-off cut, and why a *saved call* beats both — it removes a whole context re-read.

Two levers: **shorter chats, and fewer standing instructions.** Shorter chats is usually the bigger one by an order of magnitude (see the ledger's starter entries): close a chat at a natural break, keep bulk tool output out of the transcript, and let subagents absorb large reads. On current 1M-context models the default `auto` compaction window is about 400K tokens; `/autocompact <size>` sets a smaller one if long chats are the cost. The levers below are the standing-instruction half.

## Measure before you cut. The census is never where it feels like it is.

### Landmine: dedup by `requestId` or you will overcount ~2.5x

Claude Code writes **several `.jsonl` records per API response** — one for the thinking block, one for text, one for each tool_use — and **every one of them carries the same `usage` object**. Summing usage per record triple-counts. This exact mistake once made a routine look 2.5x more expensive than it was ("12.0M read over 77 turns"; deduped, 4.7M over 30 calls).

```python
# Real cost per transcript. Each subagent is its own row (<session-id>/subagents/).
# Run from ~/.claude/projects/<slug>/
import json
def measure(f):
    seen = {}
    for line in open(f, encoding="utf-8", errors="replace"):
        try: d = json.loads(line)
        except Exception: continue
        m = d.get("message") or {}
        u = m.get("usage")
        if not u: continue
        seen[d.get("requestId") or m.get("id")] = u          # <- the dedup
    calls = len(seen)
    read  = sum(u.get("cache_read_input_tokens", 0) + u.get("input_tokens", 0) for u in seen.values())
    cc    = sum(u.get("cache_creation_input_tokens", 0) for u in seen.values())
    out   = sum(u.get("output_tokens", 0) for u in seen.values())
    return calls, out, cc, read, read // max(calls, 1)

import glob
for f in sorted(glob.glob("**/*.jsonl", recursive=True)):
    print(f, "calls=%d out=%d cache_create=%d read=%d read_per_call=%d" % measure(f))
```

`output + cache_creation` are the expensive tokens; `cache_read` bills at a tenth of the input rate or less (about 0.05× on Opus and Sonnet 5.6) but is the biggest raw number and the one that responds to standing cuts.

### Where the floor actually comes from: the harness's own attachments

The transcript records what the harness injected as `attachment` records (`skill_listing`, `deferred_tools_delta`, `agent_listing_delta`, `mcp_instructions_delta`, `hook_additional_context`). That is ground truth, and the only way to prove a surface was withheld rather than assume it. Filter `skill_listing` on `isInitial` (later records are single-skill re-injections). The rest of turn 1 is the base system prompt plus built-in tool schemas — fixed, not worth attacking.

**Count every startup component, not just the one you were pointed at** — `CLAUDE.md` files, the auto-memory `MEMORY.md` (on one setup the listing was 59% of startup and `MEMORY.md`, never looked at, was 17%), total `description:` chars across installed skills, and the SessionStart hook's injection (read it from the transcript; re-running the hook can block). In one sweep three of four premises in the brief were stale and all overstated the win.

**Never accept a prior session's claim about how the harness behaves** — both ground-truth checks are free (one session shipped a "fix" for a bug that did not exist). **A change to startup context (skill listing, `CLAUDE.md`, a `SessionStart` injection) never shows in the session that made it** — it is snapshotted at session start, so probe a session opened *after* the change. To see what the harness will accept, grep the installed CLI binary for its own settings schema; it outranks the docs.

Parser snippets, the attachment table, the binary grep, the startup census commands, and the full `skillOverrides` key table: **[`references/startup-census.md`](references/startup-census.md)** — read it before measuring startup or changing a listing setting.

### Census an instruction file before editing it

Split on headings and count characters. The fat is reliably somewhere you did not expect:

```bash
awk -v h='(before first heading)' 'match($(0),/^ *(```+|~~~+)/){s=substr($(0),1,RLENGTH);gsub(/ /,"",s);f=f?(index(s,f)?"":f):s} !f&&/^#+ /{if(c)printf "%6d  %s\n", c, h; h=$(0); c=0} {c+=length($(0))+1} END{printf "%6d  %s\n", c, h}' FILE
```

Long unwrapped lines make `wc -l` useless here (rendered prose is one line per paragraph on purpose), so count chars, and map a section's lines with `awk -v A=10 -v B=40 'NR>=A && NR<=B {printf "%3d %5d %s\n", NR, length($(0)), substr($(0),1,95)}' FILE` before deciding what moves.

## The levers, cheapest first

**0. Delete the work before optimising it.** The cheapest turn is the one that never runs. Example: cutting a set of scheduled routines from 5 runs a day to 2 dwarfed every per-turn saving available anywhere else. Before censusing a surface, ask whether the thing that reads it needs to run at all, or that often. This lever is first because it is the only one that removes whole sessions rather than shaving their floor.

**1. Cap the skill listing where descriptions do nothing (routines only).** Descriptions exist to make a skill *auto-trigger*. A scheduled routine follows a fixed SKILL.md and names the skill it wants, so every description is dead weight re-read on every call. Settings, scoped per directory in `.claude/settings.local.json` (full key table in `references/startup-census.md`):

- `"skillListingBudgetFraction": 0.0005` — fraction of the context window (in characters) reserved for the listing; over budget, descriptions are dropped (lowest-priority skills first) to fit. Default 0.01.
- `env.SLASH_COMMAND_TOOL_CHAR_BUDGET: "1000"` — the same budget as a hard char number, and it overrides the fraction, so where it is set at user level, a routine must set it too. (A generous user-level value such as 100000 keeps interactive chats from silently losing descriptions; the budget is a ceiling, not a fill target — control cost through description content.)
- `"skillOverrides": {"<skill>": "name-only"}` — the surgical form: `on` | `name-only` | `user-invocable-only` | `off`. `name-only` lists the skill without its description, so `Skill(<name>)` still resolves. Use this instead of a budget in any **interactive** project: a tight budget silences skills you cannot choose (over budget, the harness silently degrades the lowest-priority skills to bare names, so they stop auto-triggering).

**Names stay listed at any budget.** That is what makes this safe: nothing loses the ability to be invoked, only the ability to fire on its own. Before applying it anywhere, grep the routine's SKILL.md for skill names it calls, and confirm none of them depends on description-triggering.

When a project `env` block is added, copy the user-level `env` verbatim first — a wholesale-replace merge would otherwise silently drop variables you set at user level (e.g. `PYTHONUTF8`).

**2. Suppress SessionStart injections for sessions that cannot use them.** A hook that orients a *person* is pure cost in an unattended run. Gate inside the hook on cwd and return a two-line pointer instead of the block, so a person who does open a chat there is not stranded. Measured: 10,270 chars -> 291.

**3. Extract, do not delete.** A rule that fires in a SITUATION moves to a snippet or sibling file with a one-line trigger left inline, so it still ARRIVES. A rule that fires EVERY turn stays. Pure rationale and receipts — the "why we chose this mechanism" paragraphs — have no runtime consumer at all and should always move out.

Verify the move mechanically, every time:

```python
orig = open(BACKUP, encoding="utf-8").read().split("\n")
new  = set(open(TRIMMED, encoding="utf-8").read().split("\n"))
for f in EXTRACTED_FILES: new |= set(open(f, encoding="utf-8").read().split("\n"))
print([l[:120] for l in orig if l.strip() and l not in new])   # must be []
```

**4. Move payloads out of the always-on path.** Lookup tables, maps, history, receipts -> a pointed-at file. Bulk payloads for another model -> a file it reads once, never a page body fetched through an MCP tool (a fetched page body lands in the transcript and is re-billed on every later call).

**5. Fewer calls beats fewer chars.** One call at 150k context costs more than 3k chars of standing text does across a whole session. Batch independent tool calls into one message; do not re-derive what a log already says; do not spawn a subagent for a two-call job.

### Two things that look like levers and are not

- **Extracting a phase that runs every time.** If the routine has to read the file at step 3, the payload is resident from turn 3 onward and you saved almost nothing while adding a step that can be skipped. Extract *conditional* and *never-needed-at-runtime* text only.
- **Re-emitting a section to compress it.** Rewriting whole sections to save characters burned ~15k output tokens for ~700 chars once already. Prefer targeted fragment replacement, or move the text verbatim.

## Hard limits on this work

- **Never buy a saving by skipping retrieval, verification, or certainty.** Savings come from cutting re-derivation and overkill process, never from cutting the checks. Spend on correctness is effectively unbounded; spend on re-deriving what was already established is the waste.
- **A budget checked against today's content is a measurement, not a bound.** Make the arithmetic hold whatever the content becomes.
- **Do not optimize the optimizer.** If a sweep is costing more than the surface it is trimming will ever save, stop and say so.

## Before you close: write the finding back

Append one dated line to `references/findings-ledger.md` — what you measured, what you changed, what it saved, and whether it is verified or still waiting on a run. A finding that only exists in a closed chat's scrollback is not a finding. If this skill is installed as a read-only copy (e.g. synced from claude.ai/Cowork), append to the source copy instead, or give the user the line to add.

Bound it: past ~25 entries, keep the newest ~15 and fold anything that has held three separate times up into this skill body as a rule. An unbounded ledger becomes the waste it was written to prevent. The ledger's starter entries were measured on one setup in mid-2026; read them for prior measurements before re-running one, and re-measure on yours.

## Moving a skill or probing a change

- **Moving a skill to `<project>/.claude/skills/`** is the biggest single listing lever (its description leaves every *other* chat), but first grep every `SKILL.md`, hook and scheduled routine for its name (a routine's cwd decides which skills it sees, so a moved skill silently stops firing), check your backup covers project skill folders, and delete the personal copy (personal outranks project and would shadow it).
- **If headless `claude -p` fails with "OAuth session expired"**, the owner runs `claude` interactively and `/login`; until then, measure from transcripts of real sessions opened after the change.

Details for both: [`references/startup-census.md`](references/startup-census.md).

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
