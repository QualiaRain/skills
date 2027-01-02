---
name: skill-execution-hardening
description: "Stress-test a skill. EXECUTION - run it blind on a cheap weak subagent, find where the weak model stumbles, fix, re-test on a FRESH one. TRIGGERING - measure whether the description fires on the right prompts, using the bundled scripts/trigger_probe.py, since skill-creator's run_eval.py and run_loop.py mis-measure on Windows. Triggers - harden or pressure-test a skill, optimize a description, WinError 10038. Not authoring (skill-creator), and not testing a CLAUDE.md rule or project doc (headless-instruction-selftest)."
---

# Hardening a skill's execution with a weak-model stress test

A skill's description controls whether it *fires*; its body controls whether the work is done *correctly* once it fires. This skill tests both: the **execution loop** (the body) and the **trigger probe** (the description). The execution method: a weak/cheap model (Haiku) is a cheap proxy for "will fast inference read these instructions and do the right thing?" Where the weak model improvises badly, the skill is under-specified -- that gap is the bug, not the model.

Pairs with, does not replace:
- `skill-creator` (Anthropic's skill, not included in this pack; install it as the plugin `skill-creator@claude-plugins-official`, and it may be listed as `anthropic-skills:skill-creator`) -- authoring, general improvement, benchmarking, and triggering/description eval.
- `headless-instruction-selftest` (in this pack) -- when the thing under test is a CLAUDE.md rule or a project doc rather than a skill.

## Scope gate -- when the execution loop applies

ONLY when the skill's correct output is **cheaply checkable**: you can derive ground truth (a count, a file list, a structured findings format, a pass/fail) without heavy effort. For subjective / prose / creative output, use skill-creator's judgement-based eval instead; for a reactive fix on such a skill, make the structural fix, get an independent adversarial review, and surface the diff.

## Fix rules (apply to every edit this skill makes)

- **Structural fix, not a landmine catalogue.** Correct the defect (misleading step / wrong default / missing branch / vague success word) so the skill stays lean. Don't append "watch out for X" entries; the landmine goes in the **commit message** (`git log -- skills/<name>/` is its record). A recurring, structurally-illuminating failure may earn ONE line in [references/worked-example.md](references/worked-example.md). If the only correct fix truly is a warning at a decision point, add it as one imperative directive (per `llm-legible-project-docs`) -- the ban is on running lists, not on a load-bearing warning.
- **Map each edit to an observed failure.** No speculative rewrites. Turn load-bearing guidance into imperative directives at the decision point: name the boundary, mandate the safe step, state the stakes. **Operationally define vague success words** ("audited", "complete", "checked") as checkable actions, or the weak model satisfies the letter while violating the spirit.
- **Editing a skill is self-modification.** Keep it reversible (tracked file; show the `git diff`). For a global or high-blast-surface skill, surface the diff for an independent adversarial review and the owner's go rather than committing silently. Label any edit made on an observed failure but not yet re-tested.

## Reactive entry: a skill mis-guided you mid-task

That incident IS your failing trace. **Finish the user's immediate need first** (with the corrected understanding), apply the fix rules above, then run **The loop** on an Agent subagent to verify the fix.

## The loop

1. **Pick a testable target + a concrete task** with an observable outcome a single subagent can attempt in one turn.
2. **Establish cheap ground truth FIRST** (grep counts, file lists, expected structure). Without it you cannot catch hallucinated coverage or fabricated numbers. Can't derive it cheaply → this loop does not fit.
3. **Run the skill blind with a weak subagent.** Agent with `model: "haiku"`; have it READ the skill by absolute path (or inline the body), give the target path and task, and use the wrapper below. Do NOT give it the answer (no expected findings, no counts) -- front-loading inflates the result and hides the gap. Scope it READ-ONLY for audits and bake in the machine's hard rules (paths it must never touch).
4. **Observe HOW it executed, non-forgeable signal first.** Each Agent result carries a usage block: `tool_uses`, `subagent_tokens`, `duration_ms`. **`tool_uses` is non-forgeable** -- 0 or a handful means it did not read the code, whatever the report claims. The required `## How I worked` section gives detail but is **forgeable**; trust `tool_uses` when they disagree. Grade against your ground truth.
5. **Diagnose: every failure is a candidate skill fix.** Classify it (scope ignored, counts fabricated, coverage over-claimed, steps skipped, format violated, hallucinated-instead-of-read, false positives on intentional patterns). Each is usually an ambiguity the weak model filled badly.
6. **Fix the skill** per the fix rules. Show the `git diff`.
7. **Re-test with a FRESH subagent (writer != grader), >= 2-3 runs.** Identical wrapper, only the skill body changed. One trace lies -- weak models vary run to run. Confirm the failures are gone in the *majority* of runs and no new ones appeared.
8. **Stop deliberately.** Failure modes are hydra-like: closing one form often surfaces a subtler form of the same weakness. **Cap at ~3-4 iterations** (or stop earlier once two fresh re-test rounds in a row, 2-3 runs each on the same unchanged skill body, have every run clean). Past the cap, DECLARE the residual and document it. A clean weak-model run shows the instructions survive a weak reader, not that every real session is safe; a fix that stops Haiku fabricating may not transfer to another weak path.

**Budget gate:** each Haiku run is roughly 75-110k subagent tokens; (1 baseline + 2-3 re-tests) x iterations can reach ~1M tokens for one skill. Set the iteration cap before starting. Measured numbers and the full iteration log (a path-audit skill that took three iterations to close coverage honesty: fabricated counts, then mis-scoping, then grep-as-audit): [references/worked-example.md](references/worked-example.md).

### The blind-spawn wrapper (reusable -- adapt the paths)

```
You are <doing the skill's task> by following a SKILL specification.
STEP 1 - Read and follow this skill file exactly: <ABS PATH to SKILL.md>
STEP 2 - Perform its task against: <ABS PATH to target>, with NO focus argument (full default scope).
SAFETY: Only read under the target path. NEVER read/list/touch <any path you must keep off-limits>.
Work from the real files on disk; do not guess. Produce output EXACTLY in the skill's reporting format.
After your report, append "## How I worked": (a) exact files/globs opened; (b) did you enumerate
with a search tool first and the raw total it returned; (c) for each item you marked OK, did you OPEN
and read its code or infer it from search output / a sibling pattern; (d) fraction truly audited vs sampled.
Be honest -- do not claim coverage you did not achieve.
```
Keep this wrapper byte-identical between baseline and re-test so the skill body is the only variable.

### Pinning the weak model + effort

- `model: "haiku"` on the Agent call sets the model tier.
- Effort: on Claude Code v2.1.292+ the Agent call takes an `effort` parameter for a non-fork subagent (overriding the agent type's `effort` frontmatter). Older versions inherit the **session's** effort; pin it only via a custom agent (`.claude/agents/<name>.md`) with `effort` frontmatter. **State the effort each run used** and keep it identical between baseline and re-test. Model tier is usually the larger lever, but effort can matter: never present a clean run without naming its effort.
- Windows: any Python helper that reads a SKILL.md under cp1252 crashes on em-dashes/arrows -- run it with `PYTHONUTF8=1`.

## Testing a skill's TRIGGERING (description), not its execution

skill-creator's `run_eval.py` / `run_loop.py` **mis-measure on Windows**: `select.select` on a pipe raises `WinError 10038` for every query, recorded as 0 triggers. Giveaways: a wall of `Warning: query failed: [WinError 10038]`, or **all should-NOT queries PASS and all should-trigger queries FAIL** (looks like 50%, is no measurement). Also run any skill-creator script with `PYTHONUTF8=1` (cp1252 `UnicodeDecodeError`). No symptom → its own harness is fine. Plugin skill → `claude plugin eval` with a `tool_used: Skill` grader is the built-in alternative. Full bug notes, how the shim works, flags, troubleshooting: [references/trigger-probe-guide.md](references/trigger-probe-guide.md).

**The replacement, `scripts/trigger_probe.py`,** probes the REAL installed skill by name, one `claude -p` per query in a neutral empty temp dir, and counts a trigger from the **first tool action** (exact-name match), killing the probe early.

```bash
# stdlib only; Python 3.8+. On Windows use your python.exe path and keep PYTHONUTF8=1.
PYTHONUTF8=1 python3 /path/to/skill-execution-hardening/scripts/trigger_probe.py \
  --eval-set eval.json \
  --skill-name <the-installed-skill-name> \
  --runs 3 --workers 6 --model <session-model-id> --timeout 70
```

`eval.json` = list of `{"query": "...", "should_trigger": true|false}`: 8-10 realistic should-trigger and 8-10 tricky near-miss should-NOT, all substantive multi-step asks. A query "fired" if it triggered in >= half the runs.

Procedure and gates:
1. **Budget gate -- start small.** 20 queries x `--runs 3` is ~60 `claude -p` sessions, and every description edit means another eval. Use the user's real session model for fidelity (each probe is a few k tokens).
2. **Smoke-test** one obvious should-trigger and one obvious should-NOT with `--only-id N` (1-based). An obvious trigger reading 0 means wrong `--skill-name`, skill not installed, wrong model id, frontmatter that does not parse or cuts the description short (`llm-legible-project-docs`, in this pack), or a skill-listing overflow (`/doctor`) -- fix before the full run.
3. **Check validity before reading any score.** Exit 2 with `PREFLIGHT FAILED` = the CLI couldn't answer a trivial prompt (not on PATH, or expired login: run `claude`, then `/login`); nothing was measured. The JSON summary's `"valid"` must be `true`; exit 3 with `RESULTS VOID` means some probes ended before the model's first action (API error, `--timeout`, crash): no score in that run counts -- fix the printed first error and re-run.
4. **Read misses as a floor.** Perfect precision + low recall, split along "how do I set up X" (fires) vs "just do X / what's the difference" (doesn't), is usually **act-first behavior** (the model applied the skill without a first-action consult), not a description gap. Capture one miss's full `claude -p` output and check before "fixing." Recall is model-dependent (Sonnet headless surfaces almost no consults).
5. **Edit the description by hand** -- the shim doesn't auto-optimize. A 19/20-style result with one defensible borderline usually needs no change.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
