---
name: gh-safe-comment-edit
description: >-
  Edits or posts a GitHub comment, PR body, or issue body through a bundled script that keeps the text UTF-8 and LF-only and re-fetches it to verify, so Windows cp1252 mojibake and CRLF doubling never reach live content. Use whenever a task writes or rewrites GitHub body text via gh or the API, mainly from Windows. Triggers - edit or fix that comment, update the PR body, add an edit note, post a comment on the issue, the comment looks mangled or shows broken characters. Not for pushing branches or opening new PRs; that is upstream-submission-walkthrough.
---

# Safe GitHub comment / body edits from Windows

Posting or editing GitHub body text programmatically from Windows has
corrupted **live upstream content** in two different ways. Both bugs are silent in a content-only
check (non-ASCII count, ``` fence count) and only show in GitHub's RENDER. Use the
bundled `ghsafe.py` for any programmatic create/modify of a GitHub body; never
hand-roll the `gh api` PATCH each time.

## The two traps it closes

1. **cp1252 mojibake.** `subprocess.run(..., text=True)` with no `encoding=` (or
   any locale-default capture) decodes gh's UTF-8 output as cp1252 before Python
   3.15, turning `—` into `â€"`. Setting `PYTHONUTF8=1` (for example in the `env` block of
   `~/.claude/settings.json`) makes new Claude Code sessions default to UTF-8,
   **but** this tool decodes UTF-8 explicitly anyway, so it is correct with or
   without that setting and outside Claude Code too.
2. **CRLF doubling (`\r\r\n`).** Writing an already-CRLF body through a Windows
   **text-mode** file (`open(path,"w")` without `newline=""`) turns every `\r\n`
   into `\r\r\n`. GitHub reads the double-CR as a paragraph break and shatters
   fenced code blocks into one box per line. `PYTHONUTF8=1` does **not** fix this
   (it's newline translation, not encoding) - this tool's `normalize()` is the fix.

## Invariants (enforced by ghsafe.py on every write)

- fetch body as **bytes -> decode utf-8** (never the locale codec)
- **normalize to `\n`-only** before posting (strips `\r` and the doubled `\r\r\n`)
- PATCH/POST via **`gh api --input -`** with a JSON payload on stdin - **never a
  text-mode temp file** (that file write is exactly what doubled the CRs)
- **round-trip verify**: re-fetch, assert 0 carriage returns + content matches
- **refuse before writing** an empty body (a failed redirect would otherwise blank
  a live PR body) or text that is already mojibake (`â€”` where `—` was meant);
  `--allow-empty` / `--allow-mojibake` override when that really is intended.
  Only text misread as Windows-1252 is recognised reliably. Misread in another code
  page (437, 850 or 852 in a console, 1250 in Central Europe), it is noticed by its
  dashes and apostrophes, but `K├Âln` and `KĂ¶ln` pass, and so do Russian `вЂ”`,
  Greek `β€”` and Japanese `窶`. If the text went through a program that may not use
  UTF-8, read the body file back as UTF-8 before you post

## Use it

Every write is public at once. Show the owner the final text and its target and wait for their go, unless
they asked for exactly this write or opted the thread into auto-replies (`gh-comment-watch`, in this pack).

Needs Python 3 and an authenticated `gh` (`gh auth status` exits 0). Use `python`
on Windows, `python3` on macOS/Linux. `SKILL` is the path to `ghsafe.py` inside the
installed skill folder (the path below is the usual one for Claude Code).

```
SKILL=~/.claude/skills/gh-safe-comment-edit/ghsafe.py

# read a body (utf-8, line endings as stored); without --out it prints. Don't save it
# with `>`: Windows PowerShell 5.1 re-encodes redirected output
python "$SKILL" get     --repo OWNER/REPO --kind comment --id 1234567890 --out current.md

# replace a body from a file (file read as bytes+utf-8; output verified)
python "$SKILL" set     --repo OWNER/REPO --kind pr --id 4936 --body-file body.md

# prepend an edit/clarification note (idempotent with --if-absent)
python "$SKILL" prepend --repo OWNER/REPO --kind comment --id 123 \
       --note-file note.md --if-absent "Edit (clarification)"

# append text to the end of a body (--sep defaults to a blank line)
python "$SKILL" append  --repo OWNER/REPO --kind issue --id 42 --text-file more.md

# post a NEW comment on an issue/PR
python "$SKILL" post    --repo OWNER/REPO --issue 4936 --body-file comment.md
```

`--kind`: `comment` (conversation comment) | `review-comment` (inline code
comment) | `issue` (issue body) | `pr` (PR body). `--id` is the comment's numeric
id for the two comment kinds (the number after `#issuecomment-` or
`#discussion_r` in its URL), and the issue/PR number for `issue`/`pr`.

**How you know it worked:** each write prints a line ending `(verified: ...)` and
exits 0 (`prepend` with `--if-absent` may instead print that it skipped because the
marker is already there). `post` prints the new comment id; keep it. Failures print
one `ghsafe: ...` line to stderr and exit non-zero - read it, don't retry blindly:

| Exit | Meaning | What to do |
|---|---|---|
| 1 | Refused before writing (usage error, empty body, mojibake, not-UTF-8 file) or a `gh` call failed | Fix the input / auth. If the message says `the write WAS applied`, only the re-fetch failed: run `get` to see what landed. |
| 2 | Written, but the re-fetch did not match | The live body changed. Run `get` (`post` names the new comment id), compare, and tell the owner before touching it again. |

**After a failed `gh` call or an exit 2, check the live text before re-running `post`,
`append` or a `prepend` that has no `--if-absent`** - if the write landed, a retry adds
the text twice.

**Author body files with `\n` endings and UTF-8.** The tool normalizes anyway, but
don't paste through a tool that injects CRLF. A leading UTF-8 byte-order mark (what
Windows PowerShell 5.1 writes with `-Encoding utf8`) is stripped when the body file
is read, so it never reaches GitHub. A UTF-16 file (what PowerShell 5.1's `>` and
`Out-File` write by default) is decoded as UTF-16; any other non-UTF-8 file is refused.
`--sep` accepts a typed `\n` as a newline. After any write the tool re-fetches
and asserts `0` carriage returns - if that assert fires, GitHub stored CRs and the
render is at risk; investigate before trusting it.

## Substantive edits get a visible edit note

GitHub keeps an edit history behind the "edited" marker, but a reader has to open it
and step through the revisions, and a revision can be deleted from it. The edit note is
what makes the change visible in the body itself — it is not just courtesy to prior
readers. So ANY edit that changes substance (adds/removes claims, rows, corrections) carries a
one-line note in the body: `**Edit:** added X, corrected Y` (or use `prepend
--if-absent` for a standalone note). Only typo/formatting-grade fixes a reader
wouldn't care to audit go noteless.

## Disclosure still applies

This tool handles MECHANICS only. If an upstream comment/PR/issue presents
Claude-derived findings and the project expects AI-assisted contributions to say so
(check CONTRIBUTING), make sure the CONTENT carries that disclosure before posting —
and that it doesn't leak private notes such as "the owner" or local paths.

## After posting an upstream comment: arm the watch

Posting a NEW comment to an issue/PR the account owner doesn't own is only half
the job — arm the event-driven watch so follow-ups don't go unanswered: see the
**`gh-comment-watch`** skill (in this pack). It sets up a `Monitor` watch that
fires on each new reply/state change and drafts on-topic answers for the owner to
approve (surfacing new-repo PRs / disagreements / anything reputational) until the
thread is resolved. Skip only for terminal sign-off comments that expect no reply.

## Self-test

`python test_ghsafe.py` - offline checks with a fake `gh` (CRLF collapse, 0-CR
payload, utf-8 round-trip, BOM and UTF-16 files, prepend/append composition, the
empty and mojibake guards, verify failures, gh failure and missing-gh paths). It
is a plain script: run it with `python`, not `pytest` (pytest collects no tests
from it). Passes under both the default and `PYTHONUTF8=1` environments. Run it
after any edit to `ghsafe.py`.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
