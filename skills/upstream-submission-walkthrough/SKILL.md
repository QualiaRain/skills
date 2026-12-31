---
name: upstream-submission-walkthrough
description: >-
  Step-by-step EXECUTION walkthrough for pushing staged fix branches to your fork and opening upstream PRs, after the bodies are drafted. Gates every outward step on your typed go, with a separate pause before the irreversible PR-open and another before the remaining PRs. Triggers - push the PRs, ship these fixes upstream, open the pull requests, send these to the maintainer, resume the PR submission. Not for drafting PR text or editing an existing comment or PR body; editing is gh-safe-comment-edit.
---

# Upstream submission walkthrough (owner-gated execution)

This skill is the **execution** half of an upstream contribution: the bodies are
drafted and the branches are staged — now the owner wants to push to their fork and
open the PRs **with themselves in the loop, one step at a time, reviewing everything.**

It exists because the push/open phase is where the **irreversible, outward-facing,
reputation-bearing** actions live (a public PR notifies the maintainer and cannot
be deleted). The whole point is to make every step legible to someone who is not a
git expert, and to never let anything reach the maintainer without the owner's
explicit word.

It sits next to two things that may or may not exist for your project, and must not
duplicate them:
- **Disclosure.** If the project's CONTRIBUTING (or the owner) asks for AI-use
  disclosure, the PR bodies arrive here already carrying it. Follow the project's
  wording; do not re-draft the bodies here.
- **A mechanical pre-submit gate.** Some projects (or the owner's own setup) have a
  pre-submit check script, contribution standards doc, or pre-push hook (fresh base,
  no submodule pollution, LF line endings, lint clean, leak scan). **If one exists,
  this skill runs it at the right moments; it does not replace it.** If none exists,
  run the project's own lint/test commands from CONTRIBUTING instead, plus
  `git diff <base>..<branch> --stat` showing only the intended files, and say that's
  what you did.

---

## 0. Before starting — model and effort check (soft)

This walkthrough drives public, near-irreversible actions against a real maintainer's
repo (a botched PR can't be deleted, only closed; the notification has already fired).
Spend intelligence in proportion to that blast surface:

- **Recommended:** the main thread runs on the **most capable model available**, at
  **high effort** (higher if the session is still verifying fixes or drafting bodies).
- **Check, don't halt on an ID.** Your system prompt usually names the session model.
  If it looks like a smaller tier (Haiku/Sonnet rather than Opus), or the owner
  mentions low/medium effort, say so plainly and ask whether they want to switch
  before the first push/open step. If they say continue, continue.
- **Effort is not self-observable.** Session effort is a harness control you can't
  set and often can't see. If it matters, ask once: *"This step opens public PRs —
  are you on your strongest model at high effort? I'll start when you say go."*
- **Subagents are fine on cheaper tiers.** Sonnet/Haiku subagents for verifying,
  linting, or reading diffs are encouraged; the recommendation is for the
  orchestrating main thread that pulls the trigger.

---

## 1. The gating discipline (how every step is run)

For **each** step below:

1. **Explain it in plain English first** — what the step does, with every technical
   term glossed inline ("rebase", "head/base", "the gate", "the hook" each get a
   one-clause explanation; don't assume git expertise). Say what is reversible vs not.
2. **Wait for a TYPED go.** The owner types "go" / a question / a redirect. **Do not
   use AskUserQuestion or multiple-choice buttons here**: before an irreversible
   public step, a typed reply is harder to give by accident than a click.
3. **Run only that step, then report** what happened before moving on.
4. **Nothing is pushed, opened, or posted without an explicit go** — and the public
   PR-open gets its own separate PAUSE (step 6 below). Silence is not consent.
   A go covers **only the step it answered**: a go on step 5 does not cover step 6,
   a go on PR #1 does not cover the rest, and a go given before a halt does not
   survive the halt. "Looks good" on a preview is feedback, not a go — ask.
5. **The outward steps** are exactly: push to the fork (step 5), open PR #1
   (step 6-7), open the remaining PRs (step 7b), and any comment or body edit on
   the upstream repo afterwards. Each one needs its own fresh go.

Keep each explanation scannable (front-loaded, tight). If the owner has been away a
while, open with a one-line recap of where the sequence is.

---

## 2. Reversibility map (state this honestly; it's what calms the anxiety)

The owner's biggest worry is usually the irreversible step. Be precise about which is
which — don't blur them to move faster, and don't overstate the escape hatch.

| Step | Reversible? | What it touches |
|---|---|---|
| Fetch / rebase / re-gate | Yes — local only | nothing leaves the machine |
| Generate PR body files | Yes — local scratch | nothing leaves the machine |
| Push branches to **the fork** | Yes — branches delete cleanly off the fork; maintainer never notified | the owner's own fork |
| **Open a PR** | **NO** — a PR can be **closed** but **not deleted**; it stays a visible closed record and the notification already fired. Deleting the fork is messy and not a clean undo — never sell it as one. | the maintainer's repo (public) |

Reframe the worst case truthfully: the worst outcome of an opened PR is **a closed
PR** — the most ordinary thing on the platform, not damage. And when the maintainer
has a track record of welcoming these (e.g. merged earlier fixes and asked for more),
the reputational risk is low. Give the owner the honest picture, then let them decide;
never pressure.

---

## 3. The canonical step sequence

Generalize the mechanics to the repo at hand. Gate each step per §1.

- **Step 1 — Freshness re-check (fetch).** `git -C <clone> fetch origin`. Read-only.
  Report whether the upstream default branch (e.g. `origin/main` or `origin/dev`) moved.
- **Step 2 — Rebase + re-gate.** Rebase every candidate branch onto the *current*
  upstream branch in a **temp worktree** (never switch the working checkout), then
  run the pre-submit gate on each — the project's or the owner's check script if one
  exists, otherwise the lint/test commands from CONTRIBUTING — until all pass.
  Rebase first: re-plant on the newest base *before* any review or push, so each PR
  shows only its own change. Halt on any conflict or gate failure and report that branch.
- **Step 3 — Generate body files.** Write each PR's body **verbatim** from the
  drafted source into a scratch dir (e.g. `.cache/pr-bodies/<N>-<branch>.md`): the
  disclosure paragraph if there is one + `### Issue` + `### Fix` (+ `### Testing`
  where it exists), NOT the `## PR N` / `**Title:**` lines (the title is a separate
  field). Use `--body-file` rather than an inline `--body` so the text isn't mangled
  by shell quoting. **Do not re-draft** — if the project accepted a disclosure wording
  before, keep it; re-drafting invites drift. If the bodies are meant to open with a
  disclosure line, confirm each file does.
- **Step 4 — Preview every PR to the owner.** Show each PR's **title + body** (verbatim) and
  the base→head mapping (`<upstream>:<default-branch>` ← `<fork-owner>:<branch>`).
  Let the owner read all of them and request edits *before* anything is pushed. (See §4.)
- **Step 5 — Push branches to the fork.** `git -C <clone> push <fork-remote>
  <branch>` per branch (NOT the upstream remote). If a pre-push hook exists it fires
  per branch; halt and report if any trips. Reversible; maintainer not notified.
- **Step 6 — PAUSE for an explicit PR-open go.** This is the irreversible gate.
  State plainly that the next action opens real PRs the maintainer will see and that
  can't be deleted. Wait for a fresh, explicit go for *this* step — a prior "go" on
  the push does not carry over.
- **Step 7 — Open PR #1 alone, then verify.** Open the highest-impact PR only:
  `gh pr create --repo <upstream> --base <default-branch> --head
  <fork-owner>:<branch> --title "<title>" --body-file <absolute-file>`. Always pass
  all of `--repo`, `--base`, `--head`: without `--head`, gh works from the current
  branch and may offer to push or fork for you, which is an outward step nobody
  approved. Then `gh pr view <url>` to confirm it rendered (title, body, any
  disclosure line intact). A wrong render → halt and report.
- **Step 7b — PAUSE again, then open the rest.** Report PR #1's URL and render, and
  wait for a fresh go before opening the remaining PRs (each still one per Bash call).
  The owner may want to see PR #1 land, or wait for the maintainer, first.
- **Step 8 — Report + record + clean up.** Report all PR URLs, update any durable
  notes the owner keeps (mark "submitted", record the URLs), delete the scratch body
  files, and commit the notes locally if they live in a repo (pushing that commit
  is another outward step: ask). A shape that works well: one
  notes file holding the drafted bodies plus a "Push sequence" section recording each
  step's outcome and the final PR URLs, so an interrupted run can resume from it.

**Stop conditions (halt and report, never push through):** a gate or hook failure;
a branch that won't cleanly rebase; PR #1 rendering wrong; any `gh pr create` that
errors or times out; or the owner asking to stop.

**A failed or timed-out `gh pr create` may still have opened the PR.** Before any
retry, check `gh pr list --repo <upstream> --head <branch> --state all` (or the
repo's PR page). A retry on top of a PR that did open creates a duplicate the
maintainer is notified about. Retry only after the owner's go.

**Not a safe preview:** `gh pr create --dry-run` prints the PR instead of creating
it, but the gh manual warns it "May still push git changes". Preview from the body
files (§4), not from `--dry-run`.

**Fork owned by an organization:** the gh manual says `--head <user>:<branch>`
does not currently support organizations as the user. Stop and ask the owner how
they want to open it (for example from the fork's page in the browser) rather than
improvising.

**After the PRs are open:** fixing a typo in a PR body or replying on the thread is
another outward step — get a go, and on Windows use `gh-safe-comment-edit` (in this
pack) so the edit isn't mangled; `gh-comment-watch` (in this pack) can follow the
threads for maintainer replies.

**Operational: open each PR with a CLEAN, standalone `gh pr create` and an ABSOLUTE
`--body-file` path.** Hooks that inspect `gh pr create` (for example, one that checks
for a disclosure line) typically read the `--body-file`, and fail if they can't
resolve it — which happens when the path is RELATIVE (the hook's cwd differs) or the
`gh pr create` is buried inside a loop / `$()` / a multi-command script. So: one PR
per Bash call, literal absolute body path, no wrapping. PR #1 alone first (verify
render), then — after the step-7b go — the remaining ones as separate Bash calls.

---

## 4. Previewing PRs (what the owner reviews before pushing)

Show, per PR: **title**, then the **body** as it will render. A disclosure sentence
repeated across many PRs may be abbreviated in the *display* for readability, but the
**file on disk must carry it in full** — and say so, so the owner knows the abbreviation
is display-only. Make clear which branch each maps to, that the base is the upstream
default branch, and that the head is the owner's fork. This is the last look before
branches leave the machine; invite edits explicitly.

---

## 5. Validation

The trigger description was probed with `skill-execution-hardening`'s
`scripts/trigger_probe.py` (in this pack; skill-creator's own trigger eval mis-measures
on Windows). Result: **precision 10/10** — ten tricky near-misses (draft a body, a
maintainer reply, a bug hunt, commit+push to the default branch, a plain rebase, an
internal-repo PR, running the gate by itself, pushing to a second install, summarizing
notes, a push to the fork's own default branch) all stayed silent. Recall under-reads
on headless Opus — models tend to act on the request rather than load a skill in a
one-shot probe — so treat recall numbers from headless probes with caution. Eval set:
`evals/trigger-evals.json`. Two near-misses were added later and are not in the
measured run: editing an already-open PR's body, and fixing a mangled upstream
comment (both belong to `gh-safe-comment-edit`).

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
