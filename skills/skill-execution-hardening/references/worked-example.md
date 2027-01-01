# Worked example: hardening a path-audit skill

The iteration log behind [../SKILL.md](../SKILL.md). Keep at most one line per recurring, structurally illuminating failure here; the rest belongs in commit messages.

Target: a path-audit skill (checks that every model-loading call in a codebase routes its cache directory correctly). Haiku via the Agent tool.
- **Baseline:** ignored scope (flagged out-of-scope files "critical"), fabricated counts ("~200+"), skipped 61/63 `pipelines/` files, claimed "95%+ follows policy" having sampled ~60%.
- **Iter 1:** scope → imperative boundary with named tempters; enumeration-first with an exact grep denominator; truthful `Coverage: X of N`. Re-test: scope respected, exact counts, no false positives — but some runs narrowed `pipelines/**` and called the rest "out of scope" to fake 100%.
- **Iter 2:** glob is recursive (subdirs IN scope); deferred-in-scope is `X < N`, never "out of scope". Re-test x2: loophole closed — but both equated "grepped all N" with "audited all N".
- **Iter 3:** "enumeration is not audit". Re-test x2: both reported PARTIAL honestly (28/138, 156/173).

Net: 4 of 5 failure classes fixed cleanly; the 5th (coverage honesty) took three iterations because it kept mutating (fabricate → mis-scope → grep-as-audit) — the central lesson this skill encodes: hydra-like failure modes.

## Provenance of trigger_probe.py

Built and validated while testing a real skill: the stock harness reported a bogus 10/20 (the all-pass/all-fail signature); this shim reported a true 19/20, the lone "miss" a defensible borderline.

## Act-first recall

`loop-engineering` scored 10/10 precision but 3/10 recall on Opus. A captured
"miss" showed Claude citing loop-engineering and "setting up the loop"
immediately after a Glob: the skill was applied, not ignored, but the probe only
counts a consult as the first tool action.

## Run-to-run variance and cost (measured in this example)

- The same skill's coverage denominator came back 240 / 111 / 152 across three Haiku runs: one trace
  lies, which is why the loop re-tests on 2-3 fresh runs.
- Haiku subagents ran ~75-110k subagent tokens each. Budget = (1 baseline + 2-3 re-tests) ×
  iterations; with hydra re-iteration this can reach ~1M tokens for one skill. Grading and the skill
  edits are the strong-model cost.
