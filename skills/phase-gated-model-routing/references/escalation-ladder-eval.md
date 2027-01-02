# Escalation-ladder eval: finding the cheapest model that reliably does a task

The full method behind the summary in [`../SKILL.md`](../SKILL.md). Prices and tier names there are dated; the method is not.

## The question this answers

"What is the *cheapest* model that **reliably** does this task?" — across a ladder of
models ordered cheap→expensive (the usual one is Haiku < Sonnet < Opus, but
any cost-ordered set works). The deliverable is a per-task verdict: the cheapest model
that clears the reliability bar, plus the tasks where *no* model does.

## Why not the naive grid

The obvious design runs **all N models × all tasks × K trials** — most of that spend is wasted. Once a cheap model reliably aces a task, running the expensive models on it tells you nothing new and burns your priciest tokens on your easiest work. Only pay Opus prices on the tasks that genuinely *need* Opus.

## The ladder: escalate one tier at a time, only on the failures

```
Wave 1  cheapest model  on ALL tasks         → tasks it aces (K/K) are DONE (cheapest is sufficient)
Wave 2  next tier       on Wave 1's misses   → tasks it aces are DONE (this tier is sufficient)
Wave 3  next tier       on Wave 2's misses   → aces: this tier;  misses: "no model reliable (under this task framing)"
...repeat for as many tiers as you have
```

Each wave runs on a **strictly smaller** set. If the cheapest model aces everything,
the later waves run on zero tasks and cost nothing. Worst case (everything escalates)
you pay the full grid — but you pay each expensive tier *only* on the tasks that
defeated every cheaper tier, which is exactly the spend you wanted to make.

The ladder's **monotonicity assumption** — *if a cheaper model reliably passes, a stronger one would too* — is the same assumption baked into the "cheapest sufficient" question itself; the ladder just stops measuring once it's answered. **Fall back to the full grid** when you need to *prove* monotonicity or rank every model on every task (monotonicity can fail — a stronger model occasionally regresses on a specific item). Note this caveat to the user rather than silently assuming it away.

## Implement it as one cascade workflow, not a subagent fan-out

The waves are **dependent** (each gated on the previous wave's results) and the savings
come entirely from **per-stage model routing** — both are exactly what a `Workflow`
script gives you and a flat subagent fan-out does not. One script, deterministic,
byte-identical prompts per model, launched twice: the cheapest tier alone, then, after you
have read its pass counts, the remaining tiers on its misses only. See the
`workflow-cost-discipline` skill for why a workflow (not parallel agents) is the right tool
when per-stage model routing is the whole point.

**Run the trials sequentially with early-exit — don't batch K up front.** The
reliability bar is K/K, so a model only stays in the running while it keeps passing.
The instant one trial fails, that model is out for this task and you escalate — so the
remaining trials (both the solver attempt *and* its judge call) are wasted work. Run
trial 1, grade it; only if it passes run trial 2; and so on. A model that's going to
fail costs you ~1 trial instead of K; a model that's reliable costs the full K (which
you genuinely need to confirm K/K). This applies the ladder's "stop measuring once the
answer is known" logic recursively, at the trial level. It trades wall-clock parallelism
for token cost — the right trade when the goal is the cheapest possible run, and "more
trials survived without a fail" is exactly what earns the higher confidence.

Sketch of the control flow (`solve`, `judge`, `allTasks`, `K` are yours to define; return `verdict` and `passes`):

```js
const LADDER = args?.tiers ?? ['haiku']           // launch 1: cheapest alone; launch 2: ['sonnet', 'opus'] on its misses
const verdict = {}, passes = {}                   // passes[id][model] = passed trials / K
await parallel(allTasks.map(task => async () => { // independent tasks run concurrently: same calls, same cost
  passes[task.id] = {}
  let assigned = null
  for (const model of LADDER) {                   // try each tier, cheapest first
    let n = 0
    for (; n < K; n++) {                          // sequential trials, early-exit
      const candidate = await solve(task, model)
      const v = candidate && await judge(task, candidate)     // strong-model judge: true/false or {solves, reason}
      if (v == null) throw new Error('ungraded')  // a dead agent() returns null: not a failed trial
      if (v !== true && v.solves !== true) break  // first fail → skip rest, escalate
    }
    passes[task.id][model] = `${n}/${K}`          // 2/3 = borderline, 0/3 = clean fail
    if (n === K) { assigned = model; break }      // K/K survived → cheapest-sufficient, DONE
  }
  verdict[task.id] = assigned ?? 'none-reliable'  // defeated every tier in this launch
}))
for (const t of allTasks) verdict[t.id] ??= 'ungraded'   // its thunk threw: rerun it, don't guess
```

## Keep the judge cheap — it's the dominant cost

The **strong-model judge is the most expensive part of the eval** (observed on one 8-task run: Opus grading dwarfed solver spend), so save on the *number* of judge calls, not the judge's strength. Main lever: the sequential early-exit loop above — a model that's going to fail gets graded ~once instead of K times. Secondary lever: if several verdicts must happen together, batch them into one judge call with structured per-candidate output.

Do **not** economize by swapping the judge down to a weak model — the verdict is what the user acts on, and a wrong "Haiku is sufficient" is the costliest error this eval can make.

## The pieces that make the verdict trustworthy

These matter as much as the ladder — a cheap eval that measures the wrong thing is worse
than no eval.

- **Reliability bar = K trials, pass only on K/K.** "Reliably" means it doesn't flake.
  K=3 with a 3/3 bar is the sensible default. Record the actual pass count (2/3 is a
  *borderline* result worth surfacing, not a clean fail) so the user sees near-misses.
  A single lucky pass is not "reliable" — that's the entire reason for K>1.
- **No answer leakage.** What the solver sees and what the grader sees must be different
  files. The solver gets the *symptom / task statement + the relevant code* and nothing
  that reveals the intended answer; the grader additionally gets the ground-truth
  reference. Describe problems by their *observable* symptom, never by their fix. If the
  solver could "explore" its way to the answer (e.g. the answer key sits in the same
  repo), isolate the workspace so it can't.
- **Grade with a strong model, and accept different-but-correct answers.** The verdict is
  the thing the user acts on, so spend intelligence on *verification*: use the strongest
  model on the ladder as the judge, regardless of which model produced the candidate. The
  judge compares candidate vs. ground truth and returns a structured verdict (e.g.
  `{solves, understands_root_cause, reason}`). A solution that differs from the reference
  but is genuinely correct must pass — you're grading the outcome, not string-matching the
  reference.
- **Pick a clear task bar and state its scope limits.** Decide deliberately what you're
  measuring. A *self-contained* bar (hand the model the exact code + symptom, ask for a
  fix) isolates "reasoning on the right code" and is cheap, but it does NOT measure
  *finding* the bug across a repo. Whatever you choose, tell the user what it does and
  doesn't cover so the verdict isn't over-read.

## How to apply, step by step

1. **Order the ladder** cheap→expensive and confirm the cost order with the user.
2. **Assemble tasks** with a ground-truth answer key per task (e.g. the fix commit on a
   branch). Stratify easy→hard if you can — it makes the escalation pattern legible.
3. **Split solver-view vs. grader-view fixtures** so there's no answer leakage.
4. **Set K and the reliability bar** (default K=3, pass on K/K).
5. **Write the cascade workflow** with per-wave `model` routing and a strong-model judge.
6. **Run the cheapest tier, look, run the rest on its misses; save the cost-vs-reliability
   table** (per task: cheapest sufficient model, pass counts at each tier tried).
7. **Report the verdict and its caveats** — the per-task cheapest-sufficient model, the
   monotonicity caveat, and the task-bar scope limit.

## Worked reference

The method above was validated on 8 real bugs (each with its fix commit as the answer key),
the cascade workflow sketched above, a leak-proof solver/grader fixture split, and an Opus
judge. To build your own, start from the sketch and the step list: the fixtures and the
answer key are the real work; the workflow itself is ~100 lines.
