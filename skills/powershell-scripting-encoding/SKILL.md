---
name: powershell-scripting-encoding
description: >-
  Keeps PowerShell scripts and their output readable across encodings and shells on Windows. Windows PowerShell 5.1 reads a BOM-less .ps1 as ANSI, so em-dashes and smart quotes mojibake; Out-File, redirection and Set-Content defaults differ between 5.1 and 7 and break Python csv, Import-Csv and jq; and $_ in a pwsh snippet launched from Bash gets eaten. Use when writing or editing a .ps1, when PowerShell writes a file another tool parses, when choosing -Encoding, or when calling pwsh/powershell from the Bash tool. Not for the Bash tool's backslash halving or bash quoting (bash-on-windows) or elevated runs (windows-elevation-uac).
---

# PowerShell scripting: encoding & cross-shell quoting on Windows

Windows ships Windows PowerShell 5.1 (`powershell`); PowerShell 7+ (`pwsh`) is a separate install, and many machines have both. Check which one will run a script (`$PSVersionTable.PSVersion`) before relying on its defaults. Three things bite when a script crosses an encoding or shell boundary.

This skill owns file and output **encodings** and the PowerShell side of cross-shell quoting. What the Bash tool does to backslashes and `$`/backticks in its own command line is `bash-on-windows`; elevated runs are `windows-elevation-uac` (both in this pack).

## Claude Code's PowerShell tool

Claude Code has a native PowerShell tool (on by default on Windows for claude.ai and Console accounts; see `bash-on-windows` for when it is enabled). Per the tools reference (https://code.claude.com/docs/en/tools-reference, checked 2026-12-31):

- It runs `pwsh.exe` when PowerShell 7+ is installed and falls back to `powershell.exe` 5.1, so the 5.1 defaults below still apply on a machine without PowerShell 7.
- When it runs on 5.1, `>` and `>>` **in the tool's own commands** write UTF-8. Do not carry that over to a `.ps1` file the owner, a scheduled task or an elevated window runs later: that is plain 5.1 with its own defaults, so pass `-Encoding` (or use .NET) in the script itself. Whether a script started with `-File` from inside the tool inherits the tool's behaviour is not documented here; don't rely on it either way.
- It starts PowerShell with `-ExecutionPolicy Bypass` at process scope (Group Policy still applies; `CLAUDE_CODE_POWERSHELL_RESPECT_EXECUTION_POLICY=1` opts out). A child `powershell` you launch, such as an elevated one, does not get that, so pass `-ExecutionPolicy Bypass` to it yourself.
- Claude Code's Edit and Write tools refuse to change a file that is not valid UTF-8 (and has no UTF-16 LE BOM). A `.ps1` saved as ANSI with non-ASCII bytes cannot be edited in place; re-save it as UTF-8 with a BOM first (the one-liner below, in its ANSI form).

## Writing a `.ps1` via the Write tool — stick to ASCII

PS 5.1 reads a script file without a BOM as ANSI (the system code page, e.g. cp1252); only a BOM makes it read UTF-8 or UTF-16. An em-dash (`—`), smart quote (`“` `’`), or other non-ASCII character written without a BOM **mojibakes** when 5.1 executes the script. When authoring a `.ps1` with the Write tool, keep the content ASCII: use `-` not `—`, straight quotes not curly. (pwsh 7+ assumes UTF-8, so it's more forgiving — but ASCII is robust across both hosts. If a script genuinely needs non-ASCII text, save it as UTF-8 **with** a BOM; 5.1 honours the BOM. To add one to an existing UTF-8 file: `$p = (Resolve-Path x.ps1).Path; [IO.File]::WriteAllText($p, [IO.File]::ReadAllText($p), (New-Object Text.UTF8Encoding $true))`. For an ANSI file, read it with `ReadAllText($p, [Text.Encoding]::GetEncoding(0))` instead; the plain call assumes UTF-8 and turns every non-ASCII character into `U+FFFD`. Check what the Write tool produced before relying on it having a BOM.) Check: `python -c "print(open('x.ps1','rb').read().isascii())"` prints `True`.

## PowerShell output another tool parses — choose the encoding explicitly

PS 5.1 (outside the Claude Code PowerShell tool's own commands, see above) defaults to **UTF-16 LE with BOM** for `Out-File`, `>`, and `Tee-Object`, and **ANSI** for `Set-Content`. Both break downstream parsers that expect UTF-8 (Python `csv.reader` / `open`, `jq`). Whenever PowerShell writes a file that another tool will read, pass an encoding — but know that **`utf8` means different things in the two hosts**:

| Host | `-Encoding utf8` writes | BOM-less UTF-8 |
|---|---|---|
| Windows PowerShell 5.1 | UTF-8 **with** a BOM | not available via `-Encoding`; use .NET (below) |
| PowerShell 7+ | UTF-8 **without** a BOM (also the default) | `utf8` or `utf8NoBOM`; `utf8BOM` adds one |

```powershell
$rows | Export-Csv out.csv -Encoding utf8 -NoTypeInformation   # 5.1: UTF-8 + BOM; 7+: no BOM
"data" | Out-File log.txt -Encoding utf8
```

A BOM is fine for many readers (`Import-Csv`, most editors), but not all: Python's `utf-8` codec leaves `\ufeff` glued to the first field or line (read with `encoding='utf-8-sig'` to strip it), some tools reject it, and text posted onward (e.g. a GitHub comment body) can carry it along. When the consumer needs BOM-less UTF-8 and the script may run on 5.1, write through .NET, which works the same on both hosts:

```powershell
$text = $rows | ConvertTo-Csv -NoTypeInformation | Out-String
[IO.File]::WriteAllText($path, $text, (New-Object Text.UTF8Encoding $false))   # $false = no BOM
```

Use a full path for `$path`: .NET resolves relative paths against the process directory, not the PowerShell location.

## Chaining Bash → pwsh — single-quote the PS snippet

`$_`, `$1`, `$?` are special in **both** bash and PowerShell. When you invoke a pwsh snippet from the Bash tool, single-quote it so bash doesn't expand `$_` (etc.) before pwsh ever sees it:

```bash
pwsh -NoProfile -c 'Get-ChildItem | ForEach-Object { $_.Name }'   # single quotes: $_ reaches pwsh intact
```

Double-quoting lets bash eat `$_` first, handing pwsh a broken snippet. (No `pwsh` installed? The same applies to `powershell -NoProfile -Command '...'`.)

Single quotes do NOT protect backslashes from the Bash tool's backslash-halving (see `bash-on-windows`, in this pack). If the snippet has a Windows path or regex, use forward slashes (`C:/Users/...`) or write it to a `.ps1` with the Write tool and run `pwsh -NoProfile -File`.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create`; one report per distinct problem, and say it was
AI-assisted. Posting from Windows? `gh-safe-comment-edit` (in this pack) keeps the text from being mangled,
and `gh-comment-watch` (in this pack) can follow the thread for replies.
