---
name: windows-elevation-uac
description: >-
  Run elevated Windows commands and system mutations safely - Start-Process -Verb RunAs, sudo for Windows, admin .reg imports, reg add, .reg authoring, BCDEDIT, diskpart, driver and INF installs, NVIDIA Profile Inspector (.nip) / QoS profiles, BitLocker. UAC is fire-and-forget, so a silent failure looks like a denied prompt: wait for an explicit go before each prompt, verify from a log written inside the elevated script, bundle work under one UAC. reg add exit 0 is NOT verification - diff before importing, read back after. Not for read-only reg query, .ps1 encoding (powershell-scripting-encoding) or Bash quoting (bash-on-windows).
---

# Elevation on Windows

`Start-Process -Verb RunAs` is fire-and-forget — stdout/exit code unreliable, and the elevated process (`cmd` or `powershell`) opens in `C:\Windows\System32`, NOT your cwd. Use absolute paths inside anything you elevate.

This skill owns the elevation step and verifying system changes. How to write the elevated `.ps1` so it survives encoding is `powershell-scripting-encoding`; quoting a command typed through the Bash tool is `bash-on-windows` (both in this pack).

**`sudo` for Windows is the same UAC under another name.** Windows 11 24H2 and later can enable it (Settings > System > Advanced > Enable sudo; off by default). It still raises a UAC prompt, so every rule below applies to it. Its default mode, `forceNewWindow`, runs the command in a new window like `runas`, so output does not come back to your shell: verify from a log, as below. Do not enable sudo, or switch it to the `disableInput` or inline (`normal`) modes, to get output back: Microsoft documents those modes as a possible escalation-of-privilege vector. (Source: https://learn.microsoft.com/en-us/windows/advanced-settings/sudo/ , checked 2026-12-31.)

- **Pause and warn before every UAC prompt — and wait for an explicit "go".** Before any `Start-Process -Verb RunAs` call: (1) describe in user-facing text what the prompt will do and why, (2) STOP your turn there and wait for the user to confirm (a "yes", "go", "ready", or equivalent), and (3) only then fire. Announcing without waiting is NOT enough — the auto-mode classifier will block it, correctly, because the user may be mid-keystroke and accidentally dismiss the prompt. Never fire two UAC prompts in quick succession even after an initial go-ahead; each one needs its own confirmation. If a prompt is canceled or declined, STOP and hand off; do not retry without explicit re-approval. **Exception:** if the user has just said something like "go ahead and fire the UAC" or "do it" in direct response to your warning, that *is* the confirmation — don't ask twice. (The auto-mode classifier has blocked announce-but-don't-wait attempts in practice.)
- A silent failure (System32 cwd, missing `cd /d` in a `.bat`, missing `-Wait`) looks identical to a denied UAC prompt. Do not conflate them.
- Before retrying, write to a known log file from inside the elevated script and read that log — silent ≠ declined.
- Never loop `-Verb RunAs` more than once without a log-based diagnosis. A re-prompt the user can't tie to the original work gets dismissed.
- After two indistinguishable failures, stop and hand off a one-liner for a shell the user has opened as administrator: `powershell -NoProfile -ExecutionPolicy Bypass -File "C:\full\path\task.ps1"`.
- Prefer `.ps1` with `#Requires -RunAsAdministrator` over `.bat` for elevated work. `cmd.exe`'s parser has landmines that have burned whole retry cycles: a `::` comment inside parens can stop the whole script with a syntax error (use `REM`), an unescaped `)` in `echo` text ends the block there, so the rest of it runs whatever the condition was (write `^)`), and `pause` blocks `-Verb RunAs -Wait`.
- Remote sessions (the owner driving Claude from another device) cannot be detected from inside the transcript — treat any UAC prompt as potentially un-clickable.
- **Bundle.** If multiple elevated operations are needed in a session, drive them from a SINGLE wrapper that does all the work under one UAC, instead of firing N prompts.

Minimal pattern (one UAC, log-based verification). `task.ps1`, ASCII only (see `powershell-scripting-encoding`, in this pack):

```powershell
#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
Start-Transcript -Path "$PSScriptRoot\task.log" -Force
# ... all elevated work here, absolute paths only ...
# after each native tool (reg, bcdedit): if ($LASTEXITCODE -ne 0) { throw "exit $LASTEXITCODE" }
Write-Output "TASK-DONE"
# No Stop-Transcript: it can close the log while PowerShell still holds back a table; that and this marker are then lost.
```

Launch and check (from the non-elevated shell, after the owner's "go"):

```powershell
if (Test-Path .\task.log) { Remove-Item .\task.log -ErrorAction Stop }   # an old log would read as this run's
Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File',"`"$PWD\task.ps1`""
Get-Content .\task.log
```

`TASK-DONE` in the log = it ran to the end. No log at all = the prompt was declined or the script never started. A log without `TASK-DONE` = it started and failed; read the error in the log before retrying.

## System mutations: write → readback → diff (registry, .reg imports, NIP/QoS, INF, BitLocker)

Elevation gets the write attempted; this gets it *verified*. Past sessions repeatedly declared success before the change actually persisted: a Game Bar `AppCaptureEnabled` write didn't survive an app restart, a profile import landed for 2 of 7 apps, a CPU affinity setting got applied to the wrong core group.

- **Diff before importing.** Never `reg import` a `.reg` without first reading the current value of every key it touches and showing the owner the diff. Past imports nearly clobbered `HDREnabled` and unrelated colour-profile values.
- **No guessing at undocumented values.** If you don't know what a value means or its valid range, say so and propose an empirical test — don't synthesize a plausible-looking write.
- **Identify before suspecting.** Before flagging a device or volume as suspicious (USB bootloader, unknown VID, rogue partition), check whether it is a known BitLocker, system, or recovery device. Unfamiliar is not malicious.
- **Round-trip verify.** After any registry write or config import: (1) read the value back, (2) diff against intent, (3) cross the persistence boundary that matters (app restart, sign-out, sleep/resume), (4) re-read. Only then report success. **`reg add` exit 0 is NOT verification.**

This does not apply to read-only queries (`reg query`, `Get-ItemProperty`) or application-level config files.

## Feedback (optional)

If this skill misfires or breaks for you, a short report helps everyone who installs it:
https://github.com/QualiaRain/skills/issues/new?template=skill-report.yml (which skill, which surface -
Claude Code / claude.ai / Cowork - your OS, what you asked, what happened). This is optional. If the person
agrees, Claude can file it with `gh issue create --repo QualiaRain/skills --title "SKILL: PROBLEM" --body-file FILE`;
one report per distinct problem, and say it was AI-assisted. `gh-comment-watch` (in this pack) can follow the
thread for replies.
