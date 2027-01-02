---
name: llm-legible-project-docs
description: >-
  Reference for structuring code projects and writing project docs - and any instruction or warning surface - so fast, cheap inference reads them correctly and ACTS on them. Use when scaffolding a project, writing or extending a CLAUDE.md, deciding where a new file belongs, debugging why a Haiku session misread the structure, or authoring any SKILL.md. Not for testing whether a fresh session actually follows a rule (headless-instruction-selftest) or cutting what CLAUDE.md costs per turn (token-efficiency-sweep).
---

# LLM-legible project structure and CLAUDE.md as a validated index

Two complementary patterns: (1) structure code projects to match training-data priors so fast inference's default guesses are correct, and (2) write project docs as a validated index that doesn't claim what hasn't been verified. The structure rule prevents one class of hallucination, the index rule another. Measurements and incidents behind the rules below: [`references/evidence-and-loading.md`](references/evidence-and-loading.md).

## Project layouts for LLM legibility — match the training-data prior

Smaller / faster models (Haiku, fast inference paths) pattern-match against training-data conventions far more than they reason from documentation. A convention-following project gets *correct default guesses*; a deviating one gets *plausible-but-wrong* guesses that fast sessions rarely verify. **The cheapest way to reduce hallucination is to make the model's default guess correct, not to add more warnings against guessing.** (The validated-index rule below prevents guessing when verification is feasible; this makes guesses correct when guessing happens anyway.)

**When designing or scaffolding any code project:**

- **File layout follows framework conventions.** Flask: `static/`, `templates/`, `routes/`. Python packages: `src/`, `tests/`, `pyproject.toml`. React: `src/components/`, `src/hooks/`, `public/`. Node: `package.json`, `node_modules/`, `dist/`. Putting things where the model expects them eliminates a whole class of "where does X live" failure.
- **Disambiguate overloaded vocabulary.** If your domain reuses words with strong training-data priors — "projects" (Claude Code projects vs game-world projects), "agents" (AI vs sales), "tasks" (Python vs Jira), "products" (SaaS vs CPG) — put a one-line glossary near the top of the project's CLAUDE.md. Fast sessions otherwise collapse to the training-dominant meaning.
- **Module docstrings as the discoverability surface.** Models expect `"""..."""` at the top of a Python file to summarize the module; don't bury the summary lower or in a sibling README.
- **README and CLAUDE.md at the project root**, not setup notes in `docs/intro.md`.
- **Script names verb-first lowercase-underscore.** `scan_prices.py`, not `ScanPrices.py` or `prices.scan.v2.py`.

**The escape hatch when you must deviate.** For each off-convention location (such as a JS file served from a Python string template), **leave a stub at the conventional location** pointing at the real one — e.g. `webapp/static/bridge.js` containing only `// SEE: webapp/bridge.py BRIDGE_JS_TEMPLATE`. A fast session that globs the conventional path lands on the truth instead of "not found → confident guess." NEVER leave a comment-only stub at a path a tool loads by itself (`eslint.config.js`, `pytest.ini`): the tool takes it as the config and the real settings SILENTLY stop applying. Make that file a real forwarder (`module.exports = require("./config/eslint.config.js")`) or move the config there.

**The fix-layer hierarchy**, ordered by **resistance to the model skipping the relevant investigation step** (validated against fast Haiku sessions):

1. **Conventional path resolves to truth** (rename file, place stub, mirror layout). *Survives even when the model investigates nothing.*
2. **Source files self-describe** (top-of-file docstring). Surfaces on any Read of the file.
3. **CLAUDE.md is exhaustive at the top** (tool routing, hard rules, glossary). Surfaces when CLAUDE.md is consulted — the default for fresh sessions, though casual queries sometimes bypass docs.
4. **Chapter files carry the detail** (EXTENDING.md, BROWSER_FLOW.md, etc.). Surfaces when the chapter is opened.

All four work when their action happens; the ranking is by what happens if it's skipped. Pick the lowest-numbered feasible layer, but don't dismiss higher ones.

**Before you test a CLAUDE.md edit with subagents, read `headless-instruction-selftest` (in this pack).** Most subagents carry the CLAUDE.md from the parent session's start, so one spawned after your edit grades the OLD text: a SILENT false fail (or false pass), not an error. That skill owns the method (which agent types read fresh disk, the prepend form, fresh `claude -p` processes).

**Verify an agent's investigation by its tool-use count, not its narrative.** Fast Haiku sometimes says "I'm reading X" while doing 0 tool uses; `skill-execution-hardening` (in this pack) treats `tool_uses` as the non-forgeable signal. Layer-1 fixes matter because they need no investigation at all.

## Project CLAUDE.md as a validated index — don't claim what hasn't been verified

Every CLAUDE.md you write — root or chapter — is read by future fast sessions with shorter attention spans than the one that wrote it. Treat each section title and one-line bullet as a **validated claim**: it must accurately describe what's in the chapter or file it points at, no more and no less. Validation is the act of reading the chapter and writing the summary truthfully, not mere mention.

**The cardinal rule: don't guess beyond the validated summary.** State it explicitly near the top of every project CLAUDE.md. Asked "where does X live / what's in Y / how does Z work", a model either tool-calls to the chapter or source, or extrapolates from the summary in context — and extrapolation is the hallucination path. Naming it as a failure mode makes the model pick the tool call. One rule replaces a long list of "don't hallucinate X" warnings.

**Progressive disclosure via index → chapter → source:**
- **Index** = project-root CLAUDE.md: always auto-loaded, tight, validated. Holds (i) tool routing for high-traffic actions, (ii) standing style and hard rules, (iii) glossary for overloaded vocabulary, (iv) a chapter index — one line per chapter file with a validated summary.
- **Chapter files** alongside the code (e.g. `EXTENDING.md`, `BROWSER_FLOW.md`, `INSTRUCTIONS.md`): operational detail for one area, loaded only when navigated to.
- **Source code**: ground truth, made self-describing by top-of-file docstrings.

Don't dump operational detail into CLAUDE.md so it auto-loads every session: it bloats context, buries the always-needed bits, and trains future sessions to skim. Extract chapter-shaped content and leave a validated one-line summary plus a pointer. The memory docs suggest keeping each CLAUDE.md under ~200 lines; `@path` imports do NOT cut cost (they load with the importer), while a subdirectory `CLAUDE.md` or a `.claude/rules/*.md` with `paths:` frontmatter loads on demand. Exact loading rules: [`references/evidence-and-loading.md`](references/evidence-and-loading.md#what-claude-code-loads-from-its-memory-docs).

**Self-protecting discipline.** When you add, rename, or significantly change a chapter file, re-walk the CLAUDE.md summary that points at it — an index entry rots once the file no longer matches it. Bake this as a checklist item into the project's contribution / extension rules.

Adopt for any project whose CLAUDE.md is auto-loaded by fast inference (measured on one restructure: fabricated paths in 1/3 cold-start Haiku sessions before, 5/5 stress tests passed after).

## Behavior-changing warnings must be imperative directives, not advisories

A gotcha in advisory voice — "X may happen," "be aware of Y," "note Z" — gets read, acknowledged, and then **worked around as usual**, defeating its purpose. When a warning must change behavior:

1. **Imperative, not descriptive.** "ALWAYS do X / NEVER do Y / STOP and verify Z before W."
2. **Name the failure cost — loudest for silent ones.** "Skip this and you get a SILENT false pass, not an error." Naming the stakes is what makes it register.
3. **Place it at the decision point** — immediately before the tool call / command it governs, not in a distant "warnings" section (this is voice *within* fix-layers 2–4).
4. **Forbid the workaround by name.** "Do NOT just work around this by <the usual move>" — or the model takes that reflex and notes the warning as a curiosity.
5. **Reserve the force for genuine gotchas.** If every line shouts, none do.

The structural fix (make the right behavior the default) is always first choice because it needs no compliance; when you must rely on words, they only work as a binding directive. Applies to every instruction surface you author — project CLAUDE.md, `~/.claude/CLAUDE.md`, SKILL.md files, snippets, chapter docs.

## SKILL.md frontmatter must survive a strict YAML parser

A skill's `description` lives in YAML frontmatter, and YAML *plain scalars* have silent hazards that **truncate or drop the description**, silently killing triggering: a colon-space (`: `, read as a nested key) and a space-then-hash (` #`, which starts a comment). A ` #` truncation leaves half the trigger text gone; unparseable YAML makes Claude Code load the body with empty metadata, so `/skill-name` still works but the model can't match the description ([skills docs](https://code.claude.com/docs/en/skills#skill-not-triggering)).

- **Fix:** use a **folded block scalar** — `description: >-` with the text on the indented line below. All punctuation is literal; no escaping or rewording needed.
- **Verify by parsing**, not by eye: load the frontmatter with a real YAML parser (PyYAML `safe_load`) and confirm `name` and the *full* `description` come back intact. Claude Code v2.1.233+ can check a folder: `claude plugin validate ~/.claude/skills`.

## Convention-matching duty

Default to convention, surface deviations (worth stating in your own `CLAUDE.md`). The elaborated 5-point duty — default-on-scaffold, surface-when-proposing, surface-when-noticed, naming prior, no cuteness — and the "forks belong in the kitchen drawer" framing: [`references/convention-matching-detail.md`](references/convention-matching-detail.md). Read it when scaffolding or naming.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
