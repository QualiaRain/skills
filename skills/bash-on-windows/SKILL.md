---
name: bash-on-windows
description: >-
  Rules for Claude Code's Bash tool (Git Bash/MSYS2) on Windows, and when to use the PowerShell tool instead. Before Claude Code 2.1.340 that tool silently halved doubled backslashes, corrupting Windows paths, regex, escapes and sed/grep patterns. Read before ANY backslash or heredoc in a Bash command, a commit message with backticks, $ or multiple lines, capturing gh/git output in Python (cp1252 mojibake), passing /c/... paths to .exe programs, grep -i with several -e patterns, nohup or background loops, or choosing Bash vs PowerShell. Not for .ps1 file encoding or PowerShell output encodings (powershell-scripting-encoding), or elevated commands (windows-elevation-uac).
---

# Bash tool on Windows - sharp edges

This skill owns what happens to text on its way through the **Bash tool's `command` field** and Git
Bash. File encodings and PowerShell's own output defaults belong to `powershell-scripting-encoding`;
elevation and UAC belong to `windows-elevation-uac` (both in this pack).

## Bash or PowerShell

On Windows, Claude Code's Bash tool runs Git Bash (MSYS2). Claude Code also has a native
**PowerShell tool**. Per the tools reference (https://code.claude.com/docs/en/tools-reference,
checked 2026-12-31):

- Windows without Git Bash: the PowerShell tool is enabled automatically.
- Windows with Git Bash: it is on by default for claude.ai and Console accounts; on Bedrock, Google
  Cloud and Microsoft Foundry set `CLAUDE_CODE_USE_POWERSHELL_TOOL=1` to enable it (`0` turns it
  off). When it is enabled Claude treats PowerShell as the primary shell and keeps Bash for POSIX
  scripts.
- It prefers `pwsh.exe` (PowerShell 7+) and falls back to `powershell.exe` (5.1).
- On Windows with Git Bash, a settings or `--disallowedTools` rule denying `Bash` also turns the
  PowerShell tool off for the session.

So: if the PowerShell tool is in your tool list, use it for Windows-native work (CIM/WMI, registry,
services, native paths, .NET) and anything containing a Windows path. Reach for Bash only when the
task is genuinely POSIX-shaped (a pipeline of Unix text tools, an existing shell script). When you do
use Bash, the traps below bite.

## The backslash-halving bug (the big one)

Before version 2.1.340, Claude Code's Bash tool on Windows **silently halved runs of backslashes** in the
`command` field before the shell saw it. That was a Claude Code preprocessing bug, not shell behaviour
(method and receipts in [reference/measurements.md](reference/measurements.md)). The
[changelog](https://code.claude.com/docs/en/changelog) for 2.1.340 says Bash commands now treat backslashes as
Git Bash does, so a command that was doubled up to survive the bug is now wrong.

**Check whether your install has it** (one Bash tool call):

```
printf '%s\n' 'a\\b'
```

Output `a\b` = the bug is active, follow this section. Output `a\\b` = your version does not halve: skip to
[the next section](#grep--i-with-multiple--e-can-abort-and-looks-like-zero-matches).

### The rule

- **Every ADJACENT PAIR of backslashes collapses to one. N arrive as `ceil(N/2)`.** `2->1`, `3->2`,
  `4->2`, `8->4`. So `\\\\` does get a pair through, but only before 2.1.340: on a newer version the
  same command is wrong. Use the file route below.
- **The next character is irrelevant.** `\\n`, `\\Users`, `\\1`, `\\]` all halve.
- **It applies everywhere in the command**: `python -c` args, `echo`/`grep`/`sed` strings,
  PowerShell content piped through, heredoc bodies. It **fires inside `<<'EOF'` and single quotes**,
  and `bash -c '...'` does not bypass it.
- **A LONE backslash is never touched.** `\n` `\t` `\x41` `\'` `\$` and a trailing `\` arrive
  verbatim. Nothing is translated; the tool turns `\\n` into `\n` and whatever reads it next does the
  interpreting.
- **Anything beyond `ceil(N/2)` is ordinary bash escaping**: in double quotes or an unquoted heredoc
  bash eats a further layer (`\\`->`\`, `\$`->`$`).
- **The PowerShell tool and the Write tool do NOT do this.**

### Loud failures self-correct; silent ones are the directive

`"\\Users"` becoming `\U` is a SyntaxError: the command fails and you re-orient. Don't block over
those. The directive is for **silent wrong data**: `sed 's/\\n/X/g'` meant to match backslash-n
becomes `s/\n/X/g` (matches a newline), and a backslash echoed into a file just vanishes, exit 0.
**Before running any Bash command where a literal `\X` (a path, a JSON escape; not a lone regex escape
such as `\.`) feeds sed/grep/awk, a non-raw string, or a file write: STOP and use the file route
below.** A 0 exit here means nothing.

Damage modes to recognise:

- **Python non-raw strings, silent half.** When the letter after the halved backslash is a valid
  escape there is no error, just wrong bytes: `\\auto` -> BEL, `\\test` -> tab, `\\new` -> newline,
  `\\bin` -> backspace. The corrupting characters are `a b f n r t v x u U N` and `0-7`; other letters
  survive, so the technique looks reliable because most paths happen to be fine.
- **Dated paths.** `0-7` are in that set via octal: `logs\\2026-08-18` halves to `\2026...` and
  Python reads `\202`. **In a path or a Python string, a digit right after a backslash means the Write-tool route.**
- **Source code with escapes.** A patch adding `"...\n"` to a file halves to a real newline inside
  the literal and the file dies with `unterminated string literal` on a line you did not think you
  touched.
- **sed/grep/regex.** `s/\\n/X/g`, `\\d`, `\\b` quietly change what they match.
- **PowerShell via Bash.** `\\Windows\\System32` literals get mangled.
- **Raw-string paths** `r'C:\\Users\\...'` survive only because Windows tolerates doubled
  separators. Coincidence, not a guarantee.

### The fix

1. **Write the script to a file with the Write tool, then run the file.** The Write path preserves
   backslashes end to end. **Any script, string or pattern containing a backslash AT ALL (escape,
   path, regex) goes in a file, never a heredoc.** Run as written: short, backslash-free one-offs via
   `python -c` or `printf`, and a one-line command whose only backslashes are lone shell or regex
   escapes (`find ... \;`, `grep 'foo\.bar'`).
2. **When it must stay inline, put no literal backslash in the text at all** and build them at
   runtime. The tool only transforms backslash characters; `chr(92)` contains none.

   ```
   BS = chr(92)
   needle = "launchers" + BS + BS + "RENDER"     # two literal backslashes
   pat    = BS + BS + "n- (.*)"                  # regex: escaped backslash, then n
   nl     = chr(10)                              # never "\n" in a pattern
   ```

   For regex use character classes: `"[0-9]"` not `\d`, `"[ " + chr(9) + "]"` not `\t`.
3. **Assert the match count on every string patch, count, `findall`, `sed` or grep** built through
   Bash. The whole failure class is a match that silently returns nothing, and "0 rows changed" reads
   as "already done". Worked examples: [reference/measurements.md](reference/measurements.md).

**Don't** wrap with `bash -c`, double up to `\\\\X`, or assume `python -c` behaves like the same code
run from a file on disk.

**A long prose or markdown document goes in the Write tool even with ZERO backslashes.** One has
broken even a quoted heredoc ("unexpected EOF while looking for matching quote"), and a body line
equal to the terminator, such as a fenced heredoc example, ends any heredoc early: the rest is parsed
as shell. If you are authoring a file's CONTENT, Write is the tool; Bash is for the file OPERATIONS
around it (`ls`, `md5sum`, `git add`).

## `grep -i` with multiple `-e` can abort, and looks like zero matches

GNU grep 3.0, which older Git for Windows versions ship, crashes with SIGABRT, `rc=134` and no output
when `-i` is combined with **two or more `-e`** patterns; 3.12 does not (check `grep --version`). With
the habitual `2>/dev/null`, the `Aborted` message is swallowed and the result reads exactly like an
honest "no matches".

- **Use `-E` with an alternation:** `grep -riE "foo|bar" .`
- If you must keep `-e`, drop `2>/dev/null` and check the exit code: `134` means the search never ran.
- "0 results with no error" is not "nothing exists". Measurement table and receipt:
  [reference/measurements.md](reference/measurements.md).

## Quoting and capture traps

### Backticks and `$` inside a double-quoted bash string EXECUTE

```
git commit -m "fix the `--force` flag handling in $BUILD_DIR"     # WRONG
```

Bash runs `--force` as a command and expands `$BUILD_DIR`. Prose about code carries both, so this
recurs constantly in commit messages. **Never build multi-line or code-mentioning text with
`-m "..."`:**

- **`git commit -F <file>`**, message written with the Write tool first. The default for anything
  longer than one plain sentence.
- **A QUOTED heredoc** `<<'EOF'` for a short message; if it fails to parse, use `-F`. A bare `<<EOF`
  still substitutes.

The same applies to any `bash -c "..."` wrapper; the rule is about the double quotes.

**The inverse: a Windows path ending in `\$var` does NOT expand.** In double quotes `\$` is a literal
dollar, so `for d in a b; do prog "C:\Users\<you>\data\$d"; echo "done $d"; done` hits the same
nonexistent path twice, and the loop still exits 0 because a `for` loop reports its last command, the
`echo`. Use forward slashes and a base variable (`base="C:/Users/<you>/data"; prog "$base/$d"`). When
a loop's result matters, add `|| rc=1` per iteration plus `exit $rc`, then read the output rather
than the exit code.

### Tabs and control characters in a Bash command

A raw tab or other control character pasted into a Bash command may be normalised or dropped before
the shell sees it. Produce it at run time instead (`chr(9)` in Python, or `printf` with a lone `\t`
in its format string) and check the bytes afterwards.

### Capturing gh/git output in Python: the cp1252 mojibake trap

When Python captures `gh` or `git` output on Windows, never let it decode as the default cp1252: it
silently mojibakes UTF-8 (an em dash becomes `â€"`). `subprocess.run(..., text=True)` with no
`encoding=` is exactly this trap before Python 3.15, which made UTF-8 the default. Capture bytes and
`.decode('utf-8')`, or pass `encoding='utf-8'` / set `PYTHONUTF8=1`. **Never post fetched content back after a misdecode**: for GitHub comments use
`gh-safe-comment-edit` (in this pack), which also handles CRLF doubling and verifies the round trip.

### `nohup cmd &` backgrounds nothing, and reports success

The Bash tool's wrapper shell exits when the command returns and takes the detached job with it, so
`nohup long_job & echo started` dies partway **and reports exit 0**. Use the tool's own
`run_in_background` parameter, and **verify a long job by its OUTPUT** (log, artifact, count), never
by its exit status.

## Git Bash path interop

- **Write paths as `C:/Users/...`** (drive letter, forward slashes): Git Bash builtins, MSYS coreutils
  and native programs all accept it. Git Bash translates its own form, `/c/Users/...`, for a native
  `.exe` only in an environment variable or an argument, and by guessing: at its start and after `=`
  (`--out=/c/x`), **but not in JSON, never in a config file or on stdin, and in code (`python -c`)
  depending on its quotes and spaces**. Where it does not, the program sees a missing file, takes its
  "not found" branch and may exit 0 with no output, which looks like a broken program.
- **The same guess garbles an argument with any other `/` in those places.** `taskkill /PID 12 /F`
  arrives as `C:/Program Files/Git/PID 12 F:/`; `reg query KEY /v NAME`, `gh api /repos/...` and
  `-f path=/docs` break the same way. Double the slash of a switch (`//PID`, `//F`, `//v`), leave it
  off in an API path (`gh api repos/...`), or put `MSYS_NO_PATHCONV=1` before the command.
- **Windows-native queries** (CIM/WMI, registry, services, .NET) need `reg.exe` and text parsing from
  Bash. The PowerShell tool does them in-process with native paths and objects.

## Optional: a warning hook

Nothing in this pack installs one. If the halving keeps biting, a warn-only `PreToolUse` hook on
`Bash` that fires on two or more adjacent backslashes is worth writing; the design that worked, and
two config traps for a path-repair variant, are in
[reference/warning-hook.md](reference/warning-hook.md).

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
