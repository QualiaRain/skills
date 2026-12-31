---
name: hook-engineering
description: Write, test, wire, or debug a Claude Code hook, and move always-on CLAUDE.md rules into just-in-time hooks that fire once per session. Use when authoring or fixing a hook, cutting per-turn context cost, enforcing a rule by mechanism instead of prose, or when a rule keeps failing to fire. Not for measuring what a session re-bills per turn (token-efficiency-sweep). Not plain settings.json or permission edits (update-config).
---

# Hook engineering

Hooks answer the most common reason instructions fail: **rules fail to ARRIVE at the point of use.** Prose in `CLAUDE.md` is read once at session start, competes with everything else in context, and is paid for on every turn whether or not the session ever does the thing the rule governs. A hook arrives at the exact moment of the action, costs nothing until then, and cannot be forgotten.

Hook scripts conventionally live in `~/.claude/hooks/` (or a project's `.claude/hooks/`) and are wired in a settings file: `~/.claude/settings.json` (all projects), `.claude/settings.json` (one project, shared), or `.claude/settings.local.json` (one project, not shared). Plugins (`hooks/hooks.json`), skill frontmatter and subagent frontmatter can carry hooks too. If you already have hooks, read a neighbouring one before writing a new one and match its style.

Minimal wiring (every hook: JSON event on stdin, optional JSON on stdout, exit 0):

```json
{"hooks": {"PreToolUse": [
  {"matcher": "*",
   "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/my-hook.py"}]}
]}}
```

`matcher` syntax: `"*"`, `""` or omitted matches everything; a value of only letters, digits, `_`, `-`, spaces, `,` and `|` is an exact name or a list (`"Edit|Write"`); anything else is an unanchored JavaScript regex. On the tool events (`PreToolUse`, `PostToolUse`, ...) it matches the tool name; on `SessionStart` it matches how the session started (`startup`, `resume`, `clear`, `compact`, `fork`). `UserPromptSubmit`, `Stop` and some others have no matcher support and **silently ignore** one, so a matcher there is not a filter. Merge into the existing `"hooks"` object rather than replacing it. Run `/hooks` (a read-only browser) to confirm the hook is registered.

Exit codes: **0** = success, Claude Code applies your JSON. **2** = blocking error: on events that can block, the action is stopped and stderr is the reason given to Claude. **Anything else** (including the 1 an uncaught Python exception gives) = non-blocking error: the action proceeds, and the owner sees a `hook failed` notice with your stderr; the model does not. Plain-text stdout (or none) with exit 0 is still success; only stdout that looks like JSON (starts with `{`) but fails to parse is a non-blocking error.

**Hook and settings edits are the owner's call.** A hook changes what every future session does, so propose the change (what it does, the diff, how you tested it) and wait for the owner's go before writing it into the live hooks folder or `settings.json`.

## The one thing that breaks hooks silently

**A bare `systemMessage` reaches the terminal, not the model.** The hooks reference defines it as a "warning message shown to the user". It is recorded in the transcript as a `hook_system_message` attachment and shown to the owner. The running session never sees it. A real warning hook shipped with this defect and ran for weeks — every warning it raised was invisible to the session it was warning.

If a hook exists to change what the session *does*, emit both channels:

```python
print(json.dumps({
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",   # must match the event that fired
        "additionalContext": text,
    },
    "systemMessage": text,               # so the owner sees it too
}))
```

`additionalContext` is what acts; `systemMessage` is what the owner reads. Claude Code wraps `additionalContext` in a system reminder that the model reads on its next request (it does not show as a chat message). The hooks reference lists it for `SessionStart`, `SubagentStart`, `UserPromptSubmit`, `UserPromptExpansion`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PostToolBatch`, `Stop`, `SubagentStop` and `PostModelSwitch`; on any other event, assume it goes nowhere. Probed live for `UserPromptSubmit` and `PreToolUse` (the text arrived labelled `PreToolUse:Edit hook additional context`).

**Verify delivery on any event you haven't personally seen work.** Fire the hook for real, then check whether the text landed in your own context. In the session's transcript JSONL (under `~/.claude/projects/`), text that shows up only as a `type: "attachment"` with `attachment.type == "hook_system_message"` went to the terminal and nowhere else. Settings-file hook edits are picked up by a file watcher, so no fresh session is needed to test one; if yours does not fire, check `/hooks` or restart the session before debugging the script. If you test with a headless `claude -p` run, **never add `--bare`**: bare mode skips hook discovery, so the hook silently never runs.

## Just-in-time context: the pattern worth reaching for

Session cost ≈ **turns × resident context**. A rule sitting in `~/.claude/CLAUDE.md` is re-billed on every turn of every chat, including the chats that never do the thing it governs. Delivered by a hook, it is paid for once, and only in sessions that actually reach for the matching tool.

Example: delegation and model-tier rules (~3k chars) only ever matter to a session about to call `Agent` or `Workflow`. Moved out of `CLAUDE.md` into a just-in-time hook, they cost ~660 tokens/turn less in every session, and the sessions that do delegate pay that once.

**The pattern to build: one config-driven "context router" hook.** This pack does not ship one; it is a small `PreToolUse` script (~100 lines) you write once. It reads a rules file such as `hooks/context-rules.json`, matches each block against the tool call, and emits the matching block's `text` as `additionalContext` — once per session per block. After that, adding a just-in-time rule is a **config edit**, not new code:

```json
{"id": "delegation",
 "tools": ["Agent", "Workflow"],
 "input_pattern": null,
 "once_per_session": true,
 "source": "~/.claude/CLAUDE.md '## Section name'",
 "text": "..."}
```

Suggested semantics: `tools` (tool names) and `input_pattern` (a regex over the tool input) are ANDed when both appear; refuse a block with neither selector rather than letting it fire on everything. Leave a stub in `CLAUDE.md` naming the block `id`, so a reader who wonders where a rule went can find it. Move text **verbatim** — never reword on extraction.

### Two rules that decide whether this saves or costs

**1. Fire once per session, essentially always.** `additionalContext` is not a transient notice — it is appended to the conversation and re-billed on every later call in that chat. A 3k-char block that fires on all ten of a session's `Agent` calls costs *ten times* what leaving it in `CLAUDE.md` would have. Claim a per-session marker file keyed to `session_id` + block id. `once_per_session: false` exists for genuine per-call gates and should stay rare.

**2. Only move rules that govern the ACTION.** `PreToolUse` fires after the model has already decided what to do and drafted the arguments. That makes it the right place for *"this spawn must route down a tier"* (governs the call) and the wrong place for *"never write in the owner's first-person voice"* (governs composition that already happened). A rule about how to **think** arrives too late and must stay inline; a rule about what an action must **satisfy** belongs in the hook.

This is the test to apply before moving anything. Most of a typical `CLAUDE.md` fails it, and that's fine — those rules belong inline.

**Maintaining the blocks.** A block that arrives too late, fires too often, or turns out to have been governing thinking rather than action is a bug worth fixing promptly — propose the change to the owner (add, retune, or pull back inline) rather than leaving it as an audit item, and apply it once they agree. Record the why in the commit message; that is the block's record. Trim in small passes rather than one sweep.

## Choosing the event

| Event | Fires | Good for |
|---|---|---|
| `SessionStart` | before the first turn | orientation, injected state |
| `UserPromptSubmit` | each user message | thresholds on accumulated state, first-prompt checks |
| `PreToolUse` | before a tool runs | gates, just-in-time rules, blocking a dangerous call |
| `PostToolUse` | after a tool returns | scanning output, reacting to results |
| `Stop` | turn ends | durability, backups, rot checks; `additionalContext` here keeps the turn going |

These are the five most hooks need; there are about thirty more (`SessionEnd`, `PreCompact`, `SubagentStop`, `PostToolUseFailure`, `InstructionsLoaded`, `FileChanged`, ...). Check the current list in the [hooks reference](https://code.claude.com/docs/en/hooks) before assuming an event does not exist.

Scheduled routines submit exactly one `UserPromptSubmit`, at call 0, when accumulated state is empty. Any hook keyed off accumulated state is therefore exempt from routines by construction — no cwd gate needed, and adding one is usually the wrong instinct.

## Cost: a hook is a process spawn

Measured on one Windows machine: each Python hook costs **~65 ms of interpreter startup**, near enough regardless of what it does. A five-hook `PreToolUse` chain totalled ~360 ms per tool call — on a 100-call session, ~36 seconds of pure overhead. Measure yours.

The consequence for design: **prefer one config-driven router over N single-purpose hooks.** A new rule should almost always be a block in the router's rules file, not a new file in `hooks/`. Write a separate hook only when it needs real computation (e.g. a gate that computes an edit's size delta, which no static block can express).

## Non-negotiables

- **Never fail loudly.** Always `sys.exit(0)`, always wrap `main()` in a bare `except`. A hook that raises exits 1: the action still runs, but the hook's context is lost and the owner gets a `hook failed` notice on every fire. Never exit 2 outside a deliberate gate — on events that can block, 2 stops the action.
- **Advisory unless it is a safety gate.** Setting `permissionDecision` (`"deny"`, `"allow"`, ... in `PreToolUse`'s `hookSpecificOutput`) blocks the call or changes whether the owner is prompted. Staying silent does not approve a call, and `"continue": false` ends the turn but does not block a `PreToolUse` call; use `"deny"` for that. Informing is the default; blocking is for privacy fences and destructive-op gates.
- **Degrade silently.** Missing config, malformed JSON, unreadable file → return nothing, exit 0. Never surface a hook's own plumbing failure as a warning to the session.
- **Self-filter rather than rely on `matcher`.** Have the hook run on every event of its type (`"matcher": "*"`) and return early when it doesn't apply. Easier to test, and the logic lives in one place.
- **Tests live beside the hook.** `test_<hook>.py` in the same folder, driving the real subprocess with real JSON on stdin. That is where acceptance criteria belong — not in a chat. Give every hook one.

## Hook shapes worth building (none are shipped with this pack)

- **Context router** + a rules JSON — the just-in-time deliverer above: config-driven, once-per-session.
- **Accretion gate** — computed state: warns only when an edit *grows* a `CLAUDE.md`, stays silent on trims, and suggests where the new text could live instead.
- **Context tripwire** — banded thresholds over the live transcript size, one fire per band.
- **Privacy fence** — a real blocking `PreToolUse` gate on paths you never want read, for contrast with the advisory hooks.

## Landmines

- A test that copies the hook to a temp dir also needs its config copied, or the hook silently reads the live one.
- A `settings.json` with a long deny list is easy to corrupt. Edit it with a script that asserts a unique anchor and re-parses the JSON before writing — never by hand, never by rewriting the whole file.
- If you run content-guard hooks, text *about* a destructive command can trip them and hang the session. Never build such text inside a shell command; `Write` the file, then `git commit -F`.
- A hook that fires on every turn is itself a per-turn tax. Gate on a band, a threshold, or a once-per-session marker before you ship it.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
