# skills

19 Claude Code skills, exported from one person's working setup and de-personalized so they run on yours.
They are Markdown instruction files (plus a few small scripts) that Claude Code loads by name; nothing here runs on its own.

## Install

Option A (one command, idempotent — copies each skill folder into `~/.claude/skills/`, skipping any folder you already have; `-Force` / `FORCE=1` replaces installed copies and keeps `mouse-dpi`'s personal `baseline.md`):

    # Windows (PowerShell)
    .\install.ps1
    # macOS / Linux
    ./install.sh

Option B (manual): copy any folder under `skills/` into `~/.claude/skills/`. No settings changes are needed; a skill triggers from its own description.

Or just clone this repo and ask Claude Code: "what is this and how do I set it up?"

Using claude.ai or Cowork instead of the terminal? See "How skills work on each surface" below — those need a ZIP upload, not a file copy.

## The 19 skills

Claude Code craft (portable, any OS):

- `sonnet-fabrication-calibration` — when to trust a cheap model's confident output, and how to check it.
- `phase-gated-model-routing` — run each phase of a task on the cheapest sufficient model; escalate on tripwires.
- `workflow-cost-discipline` — model-routing and cost judgment BEFORE launching a fan-out, audit, or deep-research run.
- `headless-instruction-selftest` — prove a CLAUDE.md rule or doc actually reaches a fresh session, with headless probes.
- `skill-execution-hardening` — stress-test a skill blind on a weak subagent; find where it breaks; re-test on a fresh one.
- `hook-engineering` — write and debug hooks; move always-on CLAUDE.md rules into once-per-session hooks.
- `token-efficiency-sweep` — measure and cut what a session or scheduled routine re-bills on every turn.
- `loop-engineering` — self-verifying agentic loops: a measurable goal, a separate cheaper verifier, a mechanical stop.
- `llm-legible-project-docs` — structure project docs so fast, cheap inference reads them correctly and acts on them.

Windows practical:

- `bash-on-windows` — the Bash tool (Git Bash/MSYS2) silently halves doubled backslashes; quoting and capture traps.
- `powershell-scripting-encoding` — PS 5.1 reads BOM-less `.ps1` as ANSI; encoding and cross-shell quoting gotchas.
- `gh-safe-comment-edit` — post or edit GitHub comments from Windows without cp1252 mojibake or CRLF doubling.
- `gh-comment-watch` — after posting to an upstream issue or PR, watch for replies and state changes and draft follow-ups; it posts only on your go unless you opt a thread into auto-replies.
- `upstream-submission-walkthrough` — step-by-step for pushing fix branches to your fork and opening upstream PRs, gated on your go at each step.
- `windows-elevation-uac` — elevated commands and system mutations (RunAs, `.reg` imports, BCDEDIT, drivers) that fail silently under UAC.
- `windows-display-fault-triage` — find WHY a display looks wrong by measuring the colour stack, not guessing.
- `pc-health-sweep` — one read-only, privacy-redacted Windows sweep turned into a ranked verdict.
- `mouse-dpi` — find a mouse's real DPI and set in-game sensitivity to a target cm/360.

Utility:

- `youtube-transcript-captions` — get a YouTube video's text via yt-dlp captions in seconds; fall back to a diarized transcript.

## Read before running (budget)

Context size, not "effort", is what makes an agent expensive: cost ≈ turns × context per turn. Six skills here can spawn subagents or headless runs and spend a lot if pointed at a big target: `workflow-cost-discipline`, `loop-engineering`, `headless-instruction-selftest`, `token-efficiency-sweep`, `skill-execution-hardening` (a trigger eval runs dozens of `claude -p` sessions), and `pc-health-sweep`'s optional analysis workflow (the sweep itself is cheap; the workflow is not). Each carries its own launch gate and budget warnings in the body — read them first, start on something small.

## Not everything is read-only

Installing is a pure file copy. Running is mostly read-only, but a few scripts change live state and are gated behind explicit flags: `mouse-dpi` (`--set`, `--yes`) and `windows-display-fault-triage` (`-FixRange`, which also switches the output to RGB, and `set_hz.ps1`). `windows-elevation-uac` ships no scripts; it is guidance for the elevated commands you run yourself. Read the flag before you pass it.

Two skills act in public: `upstream-submission-walkthrough` pushes branches and opens PRs, and `gh-comment-watch` can post replies. Both wait for your explicit go before anything is posted.

`pc-health-sweep` always redacts your profile path, user name, computer name and domain from its output. To hide more (client folders, a private drive), pass `-RedactDirs` or create the config file its SKILL.md describes.

## What might clash with your setup

- Some skills mention optional companions you may not have: a project's pre-submit check script, a hook, a CLAUDE.md rule. Each says what to do without it.
- "the owner" in a skill means you, the person running Claude Code.
- Seven skills are Windows-specific (the Windows list above, minus the two GitHub ones). They are noise on macOS/Linux; skip them.
- A few skills mention the Claude Desktop app, scheduled routines, or hooks. If you don't use those, ignore that section.
- If you already have a folder with the same name under `~/.claude/skills/`, the installer skips it — rename one of them.
- Numbers quoted inside the skills (token savings, timings, costs) were measured on one machine. Don't take them on trust; run the skill and see.
- `gh-safe-comment-edit`'s self-test is a plain script: run `python test_ghsafe.py` (pytest will find no tests in it).

## How skills work on each surface

A skill is just a folder: `SKILL.md` (YAML frontmatter with `name` and `description`, then instructions) plus optional scripts and reference files. That one folder format is used everywhere, but each surface finds skills in a different place, and the copies do not stay in sync with each other.

| Surface | Where it reads skills from | How to install this pack |
|---|---|---|
| **Claude Code** (terminal, local) | `~/.claude/skills/<name>/` (personal), `<repo>/.claude/skills/<name>/` (project, committed to git), plugin skills (`/plugin:skill`), and enterprise-managed skills. Precedence: enterprise > personal > project. Edits are picked up live. | `install.ps1` / `install.sh` (copies into personal). Or commit folders into a repo's `.claude/skills/` so everyone who clones gets them. |
| **claude.ai chat** (web + desktop app) and **Cowork** | Your account's skill list: **Customize > Skills > + > Create skill > Upload a skill**, one ZIP per skill with the skill folder as the ZIP root. Same list serves chat, Cowork, and the Word/Excel/PowerPoint/Outlook add-ins. Cowork also gets skills from installed plugins. Nothing is read from your disk. | Run `zip-skills.ps1` / `zip-skills.sh` to get `dist/<name>.zip` for each skill, then upload the ones you want. |
| **Claude Code on the web / cloud sessions** | Your account-enabled skills, plus the cloned repo's committed `.claude/skills/`. Your machine's `~/.claude/skills/` is never read. | Upload to your account, or commit into the repo. |
| **API / Agent SDK** | The Skills API, used with the code execution tool. | See Anthropic's Agent Skills docs. |

Sync is one-way and partial:

- Account skills flow **down** into Claude Code, into `~/.claude/skills/synced/`: Cowork and cloud sessions load them at session start, and a terminal session signed in with your claude.ai account (`/login`, Claude Code v2.1.273+) downloads them in the background as it starts (`CLAUDE_CODE_SYNC_SKILLS=1` makes a run wait for them; `syncClaudeAiSkills: false` turns this off; API-key and Bedrock-style sessions never sync). Those synced copies are a cache that the next sync overwrites — editing them changes nothing. Edit the source folder and re-upload.
- Nothing flows **up**: a folder in `~/.claude/skills/` never appears in claude.ai or Cowork by itself.
- In a terminal or VS Code session, a synced skill's `!` lines, `@` file references and `${CLAUDE_PROJECT_DIR}` can reach Claude as plain text, and Cowork replaces `!` lines with a placeholder. The skills in this pack rely on none of them.
- `description` can be up to 1,024 characters on every surface (the [Agent Skills spec](https://agentskills.io/specification) limit, which claude.ai's upload guide also states; `validate.py` enforces it). Claude Code shows at most 1,536 characters of `description` plus `when_to_use` in its skill listing, and with many skills installed it drops the descriptions of the ones you use least. So each description here leads with what the skill does and its main trigger phrases.
- A description must not contain `<` or `>`: claude.ai rejects the upload, and Claude Code escapes them. `validate.py` checks this too.

Treat this repo as the source of truth and every installed copy as a deployment. Change a skill here, then re-install / re-upload; do not edit the installed copies.

Docs: [Claude Code skills](https://code.claude.com/docs/en/skills) · [Use skills in Claude](https://support.claude.com/en/articles/12512180-use-skills-in-claude) · [Create custom skills](https://support.claude.com/en/articles/12512198-how-to-create-custom-skills)

## Changing a skill

Run `python3 validate.py` before you commit (CI runs it too, plus `shellcheck` on every `.sh`). It fails on errors in every `SKILL.md`: the frontmatter parses as YAML (a full parse if PyYAML is installed, as in CI), `name` matches the folder and the naming rule, the description is 1024 characters or less with no `<` or `>`, no description names a skill this pack does not ship, any body pointer to such a skill says `(not included in this pack)`, every `scripts/…` or `references/…` file the skill names exists, and there is a "Feedback" heading. It also checks that relative links in every bundled Markdown file resolve (including links with a `#section`), that bundled scripts compile or pass a syntax check, that no `.sh` has CRLF endings and no non-ASCII `.ps1` lacks a UTF-8 BOM, that this README and the issue template list every skill, and that CI runs every `test_*.py`. It warns, without failing, on unknown frontmatter keys (usually typos such as `allowed_tools`), a `SKILL.md` over 500 lines, and `description` + `when_to_use` over 1,536 characters. If you change `validate.py` itself, run `python3 -m unittest test_validate`; for `install.sh` or `install.ps1`, run `python3 -m unittest test_install`; for `zip-skills.sh` or `zip-skills.ps1`, run `python3 -m unittest test_zip_skills`. Then run the tests for any skill you touched (CI runs all of them): `python test_ghsafe.py` in `skills/gh-safe-comment-edit`, `python -m unittest test_watch_issue` in `skills/gh-comment-watch/scripts` (needs `jq`), `python -m unittest test_sens_calc` in `skills/mouse-dpi/scripts`, `python -m unittest test_trigger_probe` in `skills/skill-execution-hardening/scripts`.

Each skill also ships `evals/trigger-evals.json`: prompts that should and should not load it, many of them meant for a neighbouring skill. `validate.py` checks their format (a list of `{"query", "should_trigger"}` with both kinds, and no `& | < > ^ % ! "`, which the probe refuses through a Windows `claude.cmd`). If you change a description, re-measure it from a folder with no project `CLAUDE.md`, against a signed-in `claude` CLI (CI does not run this): `python skills/skill-execution-hardening/scripts/trigger_probe.py --eval-set skills/NAME/evals/trigger-evals.json --skill-name NAME [--runs 3] [--workers 6] [--model MODEL_ID]`.

## Found a problem?

Every skill ends with a short optional "Feedback" note. If one misfires or breaks, file a report here: https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml — which skill, which surface, your OS, what you asked, what happened. Claude can file it for you if you say so. Pull requests are welcome too; the pack's own `gh-safe-comment-edit` and `gh-comment-watch` skills exist precisely to make posting to GitHub from Windows painless.

## License

MIT — see [LICENSE](LICENSE).
