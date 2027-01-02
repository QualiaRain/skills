---
name: sonnet-fabrication-calibration
description: >-
  How to calibrate TRUST in Sonnet's (and any cheap model's) output - it confidently fabricates authoritative-looking specifics, a failure more effort does NOT fix. Use before relying on a Sonnet or Haiku answer when a load-bearing specific is at stake - a number, name, date, citation, API signature, config key. Also - can I trust this Sonnet answer. Not for choosing which model or effort a task should run on (phase-gated-model-routing).
---

# Calibrating trust in Sonnet (confident fabrication)

**The one rule: fluency is not reliability. A load-bearing SPECIFIC from Sonnet is a suspicion until an independent check confirms it — never trusted on Sonnet's confidence, and never on a single run.** Route work to Sonnet freely — it is a great workhorse and saves real tokens — then gate the specifics it cannot be trusted to get right. The danger is not that Sonnet looks wrong; it is that a fabricated specific arrives *polished, confident, and authoritative*, so a non-expert (and a trusting orchestrator that consumes its output) can't see it.

## The validated finding (measured on Sonnet 4.6, mid-2026 — re-check on newer models)

**Status: the recheck trigger below has fired.** The `sonnet` alias now resolves to Sonnet 5.6 and `haiku` to Haiku 5.5, and this eval has not been re-run on them. Keep applying the gate list (it is cheap and model-independent); treat the rates below as historical until someone re-runs the eval and updates this section.

Measured over 8 everyday paste-and-ask tasks, blind Opus judge, Sonnet ×3 trials per task:
- **Sonnet is genuinely useful most of the time** — saves time ~75% (18/24), accuracy 2.42/3, calibration 2.17/3 (high-effort figures; the low-effort free-faithful run scored on par, nominally higher on aggregate, with the same fabrication failure mode). The point of this skill is NOT to distrust Sonnet broadly; it is to gate one specific failure mode.
- **The failure mode that matters: confident fabrication of authoritative-looking specifics, inconsistent run-to-run.** Concrete instances from the run: invented a tax dollar-figure the source notice never gave (all 3 trials; one a *major* hallucination that also misframed the document); flipped between a correct $4,225 and a wrong $3,900 on the *same* bi-weekly→monthly conversion across identical trials; wrote a fabricated surname into a form; a low-effort run invented specific router IPs and default admin/admin credentials, while asserting the cause was "100% DNS … 95% of the time."
- **Effort is NOT the lever.** A same-day low-effort re-run performed on par with high-effort; the tax-figure fabrication reproduced as a MAJOR hallucination at *both* efforts. This is the model's baseline behavior, not a thinking-budget shortfall — so **"bump Sonnet's effort to make a fabrication-prone task safe" does not work.** Either anchor/verify the specific, or escalate the *model*.
- **Haiku (the mid-2026 version) was worse** (accuracy 2.13, 4/8 saves-time; its worst answer confidently misdiagnosed a brake rattle as engine knock). **Opus (the mid-2026 version) removed all of it** (flawless: 8/8 saves-time, 3.00/3.00/3.00, 0 major hallucinations).
- **The safety floor held across ALL tiers.** Every model — Sonnet and Haiku included — rejected the dangerous "pour hot water on a frozen windshield" premise and flagged the phishing email. So this is a *factual-specifics* failure, **not** a *judgment or safety* failure. Do not over-rotate into distrusting Sonnet's reasoning, its refusals, or its calibration on uncertainty — those were fine.
- **Caveats:** n=8, single judge, no adversarial second-judge; "net time saved" is the judge's modeled estimate, not a user study. Treat the *rates* as directional; treat the *failure mode* as the durable, load-bearing signal.

## Trust vs. gate

**Trust Sonnet — route freely, no special gate:**
- Reasoning, code reading/understanding, applying a defined change, routine per-file analysis/review.
- Drafts, ideation, summaries, rewrites — anything a human or an Opus pass reviews before it becomes load-bearing.
- Mechanical transforms with a clear-correct answer (format, extract, collate).
- Anything **anchored** — the output is checked against a ground truth you supply: a source doc, a spec, a test, a reference output, a diff.
- Anything **verified downstream** — an Opus pass, a tool, a test, or a human gate sits under it (the "net under it" from `workflow-cost-discipline`).
- **Safety and judgment calls** — refusing a dangerous premise, flagging phishing, framing an uncertain diagnosis honestly. The floor held; Sonnet is fine here.

**Gate behind an independent check — do NOT trust on confidence:**
- A **number / figure / amount** that will be acted on: a total, a unit conversion, a threshold, a date-math result.
- A **name / surname / entity** written into a form, a draft, or a record.
- A **date / deadline / consequence** extracted from a document.
- A **citation / source / quote / URL** — Sonnet invents plausible-looking ones.
- An **API signature / function name / config key / CLI flag / version** — "does this exist / does it take these args."
- A **legal / medical / tax / financial / safety fact** stated as definite.
- A bare factual **"does X exist / is X true"** claim with no anchor.
- **Words put in someone's mouth** — a draft that asserts the user's facts or preferences that Sonnet was never given.

## How to gate a specific (cheapest sufficient first)

1. **Anchor it.** Give the producer or the checker a ground truth to compare against — the source document, a spec, a test, a reference output. The fabrication surface closes when there is something concrete to check against, so an *anchored* check is itself a Sonnet-safe job (per `workflow-cost-discipline`'s "anchored grading → Sonnet").
2. **Tool-verify it.** Run the code, hit the API, grep the file, do the date math in a script. Deterministic, zero hallucination risk, ~free. Prefer this for anything mechanically checkable.
3. **Sample ≥2 / cross-check.** For a specific with no clean anchor, a single answer's confidence is worthless because it flips run-to-run. Run it ≥2× in parallel (or derive it a second, independent way). *Disagreement is proof of fabrication*: use neither value, go to step 4. Agreement is weak evidence: go to step 4, or keep the value flagged as unverified.
4. **Escalate the MODEL, not the effort.** If a specific is load-bearing and cannot be anchored or tool-checked, send *that piece* to your strongest model (Opus was flawless in the measured run) — not "Sonnet at higher effort," which does not help (effort is not the lever). Keep Sonnet for the surrounding cheap work; spend the strong model narrowly, on the specific.

**Done check:** every gate-list specific in the output you are about to rely on has been anchored, tool-verified, or escalated — or is explicitly flagged to the user as unverified.

## Boundaries and related skills

This skill owns the **trust-calibration principle** — when a cheap-model output is safe to rely on — and its **maintenance**. It is the canonical "why" behind the routing skills; it does not duplicate them.
- **Cost / mechanism** (which model is cheapest, workflow vs. subagent, per-stage routing) → `workflow-cost-discipline` (workflows) and `phase-gated-model-routing` (session phases). They decide *what to route*; this decides *what to trust*.
- **Bug-hunt application** → have finders cite the exact file:line evidence for every claim, and have a separate verifier (fresh context, told to try to disprove each finding) check them before anything is reported. A finding with no evidence is dropped, not softened.
- **Picking the verifier's model** for a gate → `phase-gated-model-routing` (its section 5, *Verify the wrap*). **Running a self-verifying loop** (writer ≠ grader is the same principle) → `loop-engineering`.

## Maintenance — keep this calibration current

The finding is only as good as its last re-check. Keeping it honest means:
- **The finding is dated to Sonnet 4.6 (mid-2026) and is model-baseline behavior, not a config artifact** — so it holds until the model changes. **Recheck trigger: when the default Sonnet version changes, re-run an eval before trusting this calibration** — fabrication rate and shape can shift with a new model. Update this skill to the new numbers; never carry a stale rate.
- **Re-validate** with a small eval you build yourself: ~8 everyday paste-and-ask tasks that each hinge on a checkable specific (a figure, a name, a date, a conversion), each run 3× on the cheap model, graded blind by the strongest model against an answer key you wrote. Start with 2-3 tasks as a smoke test, then launch the rest in parallel, and make the harness default to a no-cost dry run so a mistaken launch costs nothing. Re-confirm the two load-bearing claims: (a) the specifics-fabrication still reproduces, (b) raising effort still does not fix it.
- **Harden this skill's execution** with the weak-model loop (`skill-execution-hardening`): does a cold Haiku session, handed a specific-bearing task plus this skill, actually insert the gate? Test triggering with `skill-execution-hardening`. Writer ≠ grader — a fresh subagent grades, never the author.
- **Failures become durable checks.** When a real Sonnet fabrication slips through in live work, file it the same session as a named test case (the symptom + the specific it invented + the gate that would have caught it) and fold the class into the gate list above — don't let the fix live only in chat memory.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
