# Worked example: anchoring a subjective loop (video editing)

Backs the *Finding the anchor when 'done' is subjective* section of [`../SKILL.md`](../SKILL.md).

"Is this a good edit?" has no anchor. The first proxy was **"every cut lands on a transcribed word boundary"** — mechanical, caught the worst cuts, but some boundary-correct cuts still felt wrong (per the anti-pattern, the leaf was too high). The real unlock was a **ground-truth library**: the editor's own *source footage + final shipped edit* pairs, turning the goal into **"recreate this known-good output from this source"** — fully anchored. The loop: run the auto-edit → **diff against the shipped cut** → classify the *failure type* (cut placement vs missing transition vs pacing) → derive that type's mechanical test → fix → diff again. General lesson: when a domain has no top-level metric but you have examples of done-right, **diff against the examples and let the mismatches name your anchors.**
