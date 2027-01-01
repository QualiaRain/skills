# Finding the anchor: full method and anti-patterns

Backs the *Finding the anchor when 'done' is subjective* section of [`../SKILL.md`](../SKILL.md). Read
it when the short recipe there is not enough: the owner insists the task cannot be measured, an anchor
went green but the output still feels wrong, or you are about to verify an artifact against its own
pipeline.

## Why this exists

The rest of the skill assumes you already HAVE a mechanical anchor ("tests pass", "lint clean"). But
the tasks you most want to loop usually have none: *is this a good video edit? does this read well? is
this fix actually right?* — and "I can't tell" is exactly where people abandon the loop. This is the
missing step before running a loop: how to find the anchor when you don't have one.

## The core principle

**Every task is a decomposition tree, and the leaves are always mechanical.**

"Is this a good edit?" has no direct test. But it breaks into sub-questions ("do the cuts land
cleanly? is the pacing right? are the transitions preserved?"), and those break further, and at the
**leaves** there is always something you can check without judgment: a boundary, a count, a
threshold, a structural property, or a match against a reference.

This terminates because the tree is finite — keep splitting and you always hit a checkable leaf. The
reason it feels impossible at the start is that you are staring at the *root* ("is it good?") where no
anchor lives, and concluding none exists anywhere. It lives lower down.

## Anchor-finding is inside the loop, not before it

The mistake is treating "define the success metric" as a one-time setup step you must finish before
looping. You usually can't — you don't yet know which sub-properties will fail. So fold the search
into the loop itself. Each turn is in one of two modes:

```
            run the task / look at the output
                          |
              does it match what "done" means?
                   /                      \
                YES                        NO
                 |                          |
               DONE          is the gap pinned to a MECHANICAL leaf?
                                /                          \
                             YES                            NO
                              |                              |
                   fix -> verify against            DECOMPOSE the failing
                   that leaf's test                 branch one level ->
                   -> recheck                        recheck (find the leaf)
```

"Decompose further" is a legal, expected loop iteration — not a failure of planning. The loop
converges on the anchor and the fix at the same time.

## The accelerant: diff against a ground-truth library

The fastest way to decompose is to stop reasoning abstractly about "good" and diff against a
known-good example. If you have (or can assemble) pairs of **source input + the known-good output you
actually shipped**, the goal becomes the anchored, concrete *"reproduce this output from this source"*
instead of the unanchored *"make something good"*. The loop:

1. Run the task on the source.
2. **Diff** the result against the known-good output.
3. The diff is not just a pass/fail — it tells you **which branch to decompose next**. Classify the
   *type* of mismatch (e.g. "cut landed mid-word", "scene transition dropped", "pacing too slow").
4. For that failure type, **derive the mechanical test** ("every cut is within 50 ms of a transcribed
   word boundary"). The failure classification hands you the stop condition — you did not have to
   invent it up front.
5. Fix until that test passes, then diff again for the next mismatch type.

You never have to answer "is this good?" — only "does it match, and if not, what KIND of mismatch?",
which is a far smaller, checkable question. A library of your own past work is the cheapest anchor
generator there is. Worked example: [`anchor-worked-example.md`](anchor-worked-example.md).

## Anti-patterns, in full

- **Giving up at the root.** Concluding "this is subjective, can't be looped" without decomposing.
  The root is always subjective; the leaves are not.
- **Faking an anchor (optimizing a proxy that doesn't track the goal).** Picking a measurable thing
  that is *not* what you care about, just because it's measurable. The tell: the anchor goes green but
  the output still feels wrong. That feeling is real signal — the leaf you anchored on is too high;
  **decompose THAT leaf further** rather than trusting the green or abandoning anchoring entirely.
  (Word-boundary cuts that still feel off → decompose "good cut" past "lands on a word" into "lands
  on a word AND preserves the breath/beat".)
- **The circular anchor (verifying an artifact against the thing that produced it).** The subtler,
  more dangerous cousin of faking — a circular anchor *looks* rigorous and goes green. Checking a
  rendered output against the spec that generated it, against the generator's own self-tests, or
  against any tool in the producing pipeline proves only *"the producer obeyed itself"* — never *"the
  result is correct"*. The two coincide only if the spec AND the generator were already right, which
  is exactly what's in doubt. **An anchor derived from the producer is a tautology, not a test.**
  Re-derive the ground truth from a source the producer never touched: the **raw inputs**, an
  **independent fresh measurement of the output artifact** (a different tool re-reading the rendered
  file), or an **external / client-supplied spec**. This is writer ≠ grader applied to the ANCHOR, not
  just the verifying model. (Worked tell: a video edit's `event.json` was proposed as the anchor for
  auditing the rendered video — but `event.json` was the render's *input*; the real audit re-derives
  every check from a fresh transcription of the output, a direct `ffprobe`, the raw source media, and
  the client's own timecodes.)
- **Treating anchor-finding as pre-work.** Insisting on a complete metric before the first turn. You
  discover the failure modes by running; let the loop find them.
- **Anchoring everything or nothing.** Either pretending a taste call is mechanical, or refusing to
  anchor anything because *some* of it is taste. Split it: anchor what you can, surface the rest.
- **Writer == grader on the leaf.** Once you have the anchor, the thing checking it should not be the
  thing producing the work (see `skill-execution-hardening`).

Dogfood validation of this method on a weak model: [`decompose-dogfood-results.md`](decompose-dogfood-results.md).
