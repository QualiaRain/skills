# Optional: a warning hook for the backslash-halving bug

Only for Claude Code before 2.1.340, which ended the halving. On a newer version remove any hook that *doubles*
backslashes: the changelog for 2.1.341 says such a hook can make `rm` delete the wrong files.

Nothing in this pack installs a hook; by default the only defence is the rules in
[../SKILL.md](../SKILL.md). If the bug keeps biting, a small `PreToolUse` hook is worth writing; see
`hook-engineering` in this pack for how. What worked for the author:

- **Match `Bash` only.** The halving was measured on the Bash tool; the PowerShell and Write tools
  did not show it. (A hook that inspects shell commands for other reasons should match
  `Bash|PowerShell`, per https://code.claude.com/docs/en/tools-reference; this one has nothing to say
  about PowerShell.)
- **Warn, never block.** Trigger on any Bash command containing a run of two or more adjacent
  backslashes, the exact and only condition under which the transform bites, and emit the
  `ceil(N/2)` rule, the `chr(92)` recipe and the write-a-file route as `additionalContext` (so the
  session sees it) and optionally `systemMessage` (so the owner does). No `permissionDecision`. An
  earlier blocking version was retired: a hard stop on a false positive is worse than the bug.
- **Stay silent on lone backslashes** (`find ... \;`, `grep '\.py'`, `sed 's/\./x/'`), which survive
  intact.
- **Full recipe on the first hit of a session, a one-line reminder after.** `additionalContext` is
  re-billed on every later call, so a long block firing repeatedly costs more than the prose it
  replaces.
- **Prove it fires on a live Bash call,** not only in a test harness.

## Path repair in place

A hook can also *repair* drive-letter paths (swap `\` for `/` inside a `C:\...` token via
`hookSpecificOutput.updatedInput`): forward slashes dodge both corruption layers, and Git Bash
builtins, MSYS coreutils and Windows `.exe`s all accept `C:/...`. Two config traps:

- Emit `updatedInput` with **no `permissionDecision` field**. Observed on Claude Code 2.1.159:
  `permissionDecision: "defer"` alongside `updatedInput` made the harness abort the whole turn with
  `"[Tool result missing due to internal error]"` on every matching call. Omitting the field leaves
  the rewritten command to the normal permission flow. Not re-tested on later versions.
- **Never** use `"allow"` there; it bypasses permission checks.

A path-repair hook does nothing for the non-path cases (regex, escapes, sed), so the rules stand
either way: prefer PowerShell for Windows-native work, and write `C:/...` with forward slashes when
you do reach for Bash.
