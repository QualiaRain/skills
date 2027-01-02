# Working on this repo

A public, de-personalized pack of Claude Code skills. Rules for any agent editing it:

## Keep it de-personalized
- No real names, usernames, hostnames, paths under a real home folder, project names, or account IDs. Use placeholders such as `[game]`, `<your-repo>` in bodies, and plain words (no `<...>`) in descriptions.
- Don't rewrite git history to scrub old text; fix it forward.
- Personal or workspace-specific skills (for one person's Notion, inbox, home) don't belong here.

## Skill format
- `skills/<name>/SKILL.md` with frontmatter `name` + `description` only. claude.ai uploads reject other keys.
- Description: at most 1,024 chars, no `<` or `>`, says *when* to use the skill. Body under 500 lines; move detail into `references/`.
- Every body ends with a `Feedback` heading. Every skill has `evals/trigger-evals.json` with both should-trigger and should-not cases.
- Adding or renaming a skill means updating the README count and list and the issue-template dropdown.

## Before you push
- `python3 validate.py` must pass with no errors. Read its warnings too.
- `python3 -m unittest test_validate` plus the tests of any skill you touched. Every new test file (Python `test_*.py`, Node `*.test.js`, Pester `*.Tests.ps1`) needs a step in `.github/workflows/validate.yml`; a Pester file under `tests/powershell/` is picked up by `run-pester.ps1`. validate.py errors on an unwired test file and warns on a skill script that no test names, so a new script needs a test too.
- Shell scripts: LF endings, `shellcheck` clean. `.ps1` with non-ASCII text: UTF-8 with BOM (PowerShell 5.1 reads BOM-less files as ANSI).

## Pull requests
- Open as draft, mark ready when done. Codex reviews on ready-for-review. Merge only after its code and security review are in, every finding is fixed or answered, and CI is green.
- What Codex keeps catching here, so check it yourself first:
  - failure and retry paths: a second failed run, a half-written state file, a marker left behind after migration;
  - hand-rolled parsers (Markdown, YAML fallback, encodings): fences that end with their container, quote styles, anchors, BOM order (UTF-32 before UTF-16);
  - commands a script prints for the user to run: they must run as printed, paths quoted;
  - composed regexes need parentheses around each part; on Windows, stopping an npm-shim CLI must kill the whole process tree;
  - a step that failed or never ran is reported as that, never as a pass, a "no" or an empty result;
  - nothing deletes a folder before checking it is not also the source, and a user's old copy is moved aside, not deleted;
  - PowerShell: `-File script.ps1 -List a,b` passes one string, and 5.1 lacks parameters that 7 has;
  - a test that passes on the code before the fix proves nothing: run it there first.
