# Evidence and loading facts behind llm-legible-project-docs

Backs [`../SKILL.md`](../SKILL.md). Read it when you need the measurement behind a rule, or the exact
rules for what Claude Code auto-loads before deciding where a piece of project detail lives. Numbers
come from one setup; re-measure before relying on them.

## What Claude Code loads (from its [memory docs](https://code.claude.com/docs/en/memory))

- The docs suggest keeping each CLAUDE.md under 200 lines.
- `@path` imports organize a long file but do **not** cut its cost: imported files load together with
  the CLAUDE.md that imports them (up to four hops deep).
- Two mechanisms do load on demand, and suit area-specific detail: a `CLAUDE.md` in a subdirectory
  loads once Claude reads or edits a file there, and a `.claude/rules/*.md` file with `paths:`
  frontmatter loads only when Claude works on matching files.
- Project-root CLAUDE.md is re-read from disk after `/compact`; on-demand files load again only when
  next triggered.

## Fix-layer hierarchy: where it was validated

The four-layer hierarchy was validated against fast Haiku sessions in a cold-start audit of a real
Flask web-app project. In that audit the "projects" glossary and the EXTENDING.md routing row both
appeared to fail against stale subagents (they carried the parent session's start-of-session
CLAUDE.md), then both worked in fresh context.

## Validated-index restructure, measured

Pre: 1/3 cold-start Haiku sessions fabricated paths/structure on casual queries (invented
`webapp/static/bridge.js` and a non-existent cache folder). Post (cardinal rule + index/chapter
pattern): 5/5 stress tests passed — each Haiku identified the underlying ask, navigated the chapter
index, opened the source, cited real lines.

Self-protecting checklist example: one project's `EXTENDING.md` discoverability checklist has an item
that says "if you added/renamed a chapter file referenced from CLAUDE.md, re-check that the one-line
summary in CLAUDE.md is a validated description of the chapter's actual content."

## Advisory warnings ignored

Seen repeatedly: PowerShell→bash gotchas in CLAUDE.md ignored *while the session admits they were
mentioned*; the subagent-stale-CLAUDE.md caching note forgotten though it lives in four separate
docs. The canonical motivating case is a silent "it worked when it hadn't" failure that a
passively-worded gotcha failed to prevent.

## Frontmatter truncation incident

A bulk em-dash cleanup of descriptions silently truncated `windows-elevation-uac` at a `#Requires`
token; converting the affected descriptions to block scalars fixed the whole class.
