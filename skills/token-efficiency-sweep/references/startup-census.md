# token-efficiency-sweep - startup census and skill-listing details

Lookup material and recipes behind [`../SKILL.md`](../SKILL.md): which `attachment` records show what the harness injected, how to prove what the harness sent and what it accepts, the `skillOverrides` key table, the startup-component census, moving a skill out of `~/.claude/skills`, and what to do when headless `claude -p` fails. Read it when censusing startup cost, before changing skill-listing settings, or before moving a skill.

## Where the floor actually comes from: read the harness's own attachments

The transcript records what the harness injected, as `attachment` records. This is ground truth, and the only way to prove a surface was withheld rather than assume it:

| `attachment.type` | what it is |
|---|---|
| `skill_listing` | the exact skill listing sent — has `content`, `names`, `skillCount`, `isInitial` |
| `deferred_tools_delta` | the deferred-tool name list |
| `agent_listing_delta` | the available-agent-types block |
| `mcp_instructions_delta` | per-MCP-server instructions |
| `hook_additional_context` | whatever a SessionStart hook injected |

A few lines read the first of these. Always filter on `isInitial` — later `skill_listing` records are single-skill re-injections, not the budget:

```python
# Print the initial skill listing a session was sent. Arg: path to a session .jsonl
import json, sys
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try: d = json.loads(line)
    except Exception: continue
    a = d.get("attachment") or {}
    if a.get("type") == "skill_listing" and a.get("isInitial"):
        print(a.get("skillCount"), "skills,", len(a.get("content", "")), "chars"); break
```

Field names are as observed in mid-2026; check one record before trusting a parser. Plugin skills may be listed and budgeted differently from local ones, so split local (`~/.claude/skills`) from plugin entries before judging a result.

The rest of turn 1 is the base system prompt plus built-in tool schemas, which is fixed and not worth attacking.


## Measuring the skill listing: two free ground-truth methods

Never accept a prior session's claim about how the harness behaves. Both of these
cost nothing and settle it in one call. A session that skipped them shipped a
"fix" for a bug that did not exist.

**1. What the harness actually sent the model.** It writes its own listing into the
session transcript as an `attachment` record of `type: "skill_listing"`. That is
ground truth - it is the only way to prove a skill was silenced rather than infer it.
Use the snippet above on a session's `.jsonl`
in `~/.claude/projects/<project-slug>/`, extended to print `names` if you need the list.

Filter on `isInitial` - later records are mid-session re-injections of one skill,
not a budget measurement. Startup context is snapshotted at session start, so
**no edit to it is ever visible to the session that made it** (a hook edit is live at
once); probe a session that opened *after* the change, or you are measuring the old state.

**2. What the harness will accept.** The installed CLI binary has its JS bundle
embedded and carries its own settings schema as literal strings. This outranks the
docs, because it is the code that will actually run. The binary's path varies by
install (`which claude` / `where claude`; a native install is usually
`~/.local/bin/claude`, an npm install has a `cli.js` instead — grep that):

```
LC_ALL=C grep -a -o '.\{0,120\}"name-only".\{0,300\}' "$(which claude)" | head
```

Verified against the binary on v2.1.233, and cross-checked against code.claude.com/docs/en/skills; re-run the grep on your version (no output: go by the docs page):

| key | effect |
|---|---|
| `skillOverrides: "on"` | name + description listed (default when absent) |
| `skillOverrides: "name-only"` | name listed, description dropped; **still model-invocable** |
| `skillOverrides: "user-invocable-only"` | absent from the model's listing; **model cannot invoke it** (errorCode 7); owner can still type `/name` |
| `skillOverrides: "off"` | hidden from model and from the `/` menu |
| frontmatter `disable-model-invocation: true` | forces `user-invocable-only` for that skill everywhere, no settings entry needed |
| `skillListingMaxDescChars` | per-skill description cap, default **1536**; truncates with an ellipsis |
| `skillListingBudgetFraction` | fraction of the context window **in chars**, default 0.01 |
| `SLASH_COMMAND_TOOL_CHAR_BUDGET` | env override for that budget |

Pick `name-only` when the model should still be able to reach the skill; pick
`user-invocable-only` when it genuinely never applies in that project.

## The budget is a ceiling, not a fill target

When the listing exceeds the budget the harness does not truncate evenly - it
switches to priority mode and **silently degrades the lowest-priority skills to
bare names**, so they can no longer auto-trigger. A tight ceiling therefore
starves skills at random as the collection grows. Control cost by controlling
description **content**; keep the ceiling well above it (e.g. 100,000 chars).

## What actually costs what

Measure before optimising - in one sweep, three of the four premises in the brief
were stale or false, and all three overstated the win. Count every startup
component, not just the one you were pointed at:

```
wc -c ~/.claude/CLAUDE.md <project>/CLAUDE.md \
      ~/.claude/projects/<slug>/memory/MEMORY.md
```

plus the total length of the `description:` fields across your installed
`SKILL.md` files:

```python
# description chars per installed personal skill, largest first
import glob, os, re
rows = []
for f in glob.glob(os.path.expanduser("~/.claude/skills/*/SKILL.md")):
    fm = re.match(r"\ufeff?---[ \t]*\n(.*?)^---[ \t]*$", open(f, encoding="utf-8").read(), re.S | re.M)
    if not fm: continue                                      # no frontmatter
    m = re.search(r"^description:(.*?)(?=^\S|\Z)", fm.group(1), re.S | re.M)
    if m: rows.append((len(m.group(1).strip()), f))
print("total", sum(n for n, _ in rows))
for n, f in sorted(rows, reverse=True)[:15]: print(n, f)
```

Also count the SessionStart hook's injection - read it out of the session's own
transcript rather than re-running the hook, which can block. On one setup the
skill listing was 59% of startup, but the auto-memory `MEMORY.md` was second at
17% and had never been looked at. Only `MEMORY.md` loads at startup; the
individual memory files load on recall and cost nothing until then.

## Moving a skill out of `~/.claude/skills`

Project skills live in `<project>/.claude/skills/<name>/` and load only when cwd
is that project (or a parent) - that is the biggest single lever, because it
removes the description from every *other* chat. Two traps before moving any:

- **Backup orphaning.** If you back up or sync `~/.claude/skills`, check whether
  that backup also covers project skill folders; a move can silently drop a skill from backup.
- **Broken chains.** Grep every `SKILL.md`, hook, and scheduled routine for the
  name first. A routine's cwd decides which skills it can see, so a moved skill
  silently stops firing for it, with no error.

Personal skills outrank project ones of the same name, so a leftover copy in
`~/.claude/skills` shadows the moved one.

## If headless `claude -p` fails

A fresh-session probe via `claude -p` is the cleanest way to see a settings change
take effect. If it fails with "OAuth session expired and could not be refreshed",
the CLI's login has lapsed: run `claude` in an interactive terminal and use
`/login` (the owner's step, not the session's). Until then, measure from the transcripts of real
sessions opened after the change instead.
