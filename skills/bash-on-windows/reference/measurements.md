# bash-on-windows: measurements, receipts and worked failures

The rules live in [../SKILL.md](../SKILL.md). This file keeps the evidence behind them: how each
behaviour was measured, so it can be re-measured when Claude Code changes, and the real failures that
put each rule there. Dates are when the behaviour was observed on one Windows machine, not guarantees
about your version.

## Backslash halving: how it was measured

Submit a **quoted** heredoc `<<'EOF'` (bash does no processing inside it) containing runs of 1-8
backslashes, and dump the bytes with `od -c`. Recorded input carried 1,2,3,4,5,6,7,8 backslashes;
bash's stdin received **1,1,2,2,3,3,4,4**. The same 1-8 probe through the PowerShell tool came through
with all eight intact. Measured on Claude Code 2.1.x on Windows before 2.1.340, whose changelog
announces the change. Re-run the probe after an update rather than trusting this table.

Layering example: `"a\\\\b"` in the command field -> the tool halves it to `a\\b` -> bash's
double-quote rules -> `a\b`.

## Receipts for the silent Python cases

- **Letter-dependent corruption (2026-08-09).** `'scripts\\auto_resume.py'` became
  `scripts\x07uto_resume.py` (BEL) while `'scripts\\hue_guard.py'` in the same command survived. Two
  `.ps1` patches failed in a private project; the Write-tool rewrite of the same edit worked first try.
- **Dated paths via the octal branch (2026-08-21).** A `python - <<'PY'` heredoc patching a
  reconciliation doc turned `'notes\\logs\\2026-08-18-meeting'` into `notes\logs\x826-08-18-meeting`
  in all three of its Windows paths. Writing a `.py` file with the Write tool fixed them first try.
- **Escape sequences in source code (2026-08-21).** A heredoc patch adding `"...\n"` to a 3,000-line
  Python file halved to a real newline inside the literal and the file died with
  `SyntaxError: unterminated string literal`. The path-shaped rule was already in the skill and did
  not fire, because the payload was `\n`, not a folder name. Third chat running to hit it.
- **Prose with zero backslashes (2026-08-21).** A `cat > pack.md <<'EOF'` writing a deliverable died
  with "unexpected EOF while looking for matching quote". Every backslash rule stayed silent because
  there was no backslash; the Write-tool rewrite worked first try.

## Two failures, worked

Both happened in a session that **had this skill available**, ten minutes apart. That is the case for
a warning hook ([warning-hook.md](warning-hook.md)), not just the prose.

**Case 1 - the lucky one, because it threw.** Inside `python - <<'PYEOF'`, intending to count two
literal backslashes in a file:

```
src.count('launchers\\\\RENDER')     # written: 4 backslashes
src.count('launchers\\RENDER')       # arrived: 2  -> ONE literal backslash
```

The file contains two, the needle had one, the count was 0, and an `assert` caught it. Correct
version, no literal backslash anywhere:

```
BS = chr(92)
n = src.count("launchers" + BS + BS + "RENDER")
assert n > 0, "needle not found"
```

**Case 2 - the dangerous shape.** Inside another quoted heredoc, a regex meant to match a
JSON-escaped newline (the two characters backslash and `n`):

```
re.findall(r'\\n- (...)', seg)       # written: 2 backslashes
re.findall(r'\n- (...)', seg)        # arrived: 1 -> regex \n -> a REAL newline
```

It returned **0 matches, no error, exit code 0**, and "0 results" reads exactly like "there is
nothing there". Case 1 cost a minute; case 2 is the one that ships a wrong conclusion into a durable
record. Correct version:

```
pat = chr(92) + chr(92) + "n- (.*)"  # regex: escaped backslash, then 'n'
hits = re.findall(pat, seg)
```

## `grep -i` with multiple `-e`: the measurement

Measured 2026-08-25 on Git for Windows' GNU grep 3.0 (MSYS2), every combination:

| form | result |
|---|---|
| `grep -ci -e A -e B` | **rc=134, aborts** |
| `grep -ci -e A -e B -e C` | **rc=134, aborts** |
| `grep -cil -e A -e B` | **rc=134, aborts** |
| `grep -ci -e A` (one pattern) | rc=0, works |
| `grep -c -e A -e B` (no `-i`) | rc=0, works |
| `grep -ciE "A|B"` | rc=0, works |

Pattern length and count do not matter; `-i` plus two or more `-e` is the whole trigger.

Receipt: one session hit this twice. A two-term `grep -ril -e ... -e ...` scan of a folder reported
clean, and a `grep -i -e heredoc -e "Write tool"` check of this skill's own file reported a rule
absent that was present in seven places, nearly producing a duplicate edit. Both were caught only by
reading the file directly.

Re-measured 2027-01-02 on GNU grep 3.12 (Git for Windows 2.56.1): the same forms with two patterns all
work, rc=0 and the right counts. Newer Claude Code builds can answer some read-only Bash commands (such as
`cat notes.txt | grep TODO`) inside Claude Code without starting the programs they name (see the
tools reference: https://code.claude.com/docs/en/tools-reference), so whether a given `grep` call
reaches MSYS grep at all now depends on the command. The `-E` alternation is safe either way.

## Background jobs and loops

- **`nohup cmd &` (2026-08-21).** A 67-item render started as `nohup ... & echo started` died at item
  6 when the Bash tool's wrapper shell exited, and the tool reported exit 0.
- **`\$var` at the end of a Windows path (2026-08-29).** A loop over
  `"C:\Users\<you>\data\$d"` ran twice against the same literal `...\data$d` path; both iterations
  failed instantly, the loop's last command was an `echo`, and the background-task notification said
  success.
- **MSYS paths to native programs (2026-08-21).** A hook under test, given a `/c/Users/...`
  transcript path in its JSON input, correctly took its "file missing" branch and printed nothing,
  which looked like a broken hook. Re-measured 2027-01-02: the same form arrives as `C:/...` at the
  start of an argument, after a `=` in one (`--out=/c/x`, `p="/c/x"`) and in `open("/c/x")`. It arrives
  unchanged in `open('/c/x')`, after a space (`p = "/c/x"`, `import os; open("/c/x")`) and in JSON
  (`{"p":"/c/x"}`).
