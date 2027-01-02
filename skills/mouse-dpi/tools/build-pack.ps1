<#
.SYNOPSIS
  Build the shareable mouse-dpi pack from the local skill folder.

.DESCRIPTION
  Copies ~/.claude/skills/mouse-dpi into this repo's root (the repo root IS the
  skill folder, so a recipient installs with one clone or install.ps1), leaving
  out the owner's personal files, then runs the two ship gates from the
  export-skill-pack method:
    1. scrub gate  - greps the result for personal markers and FAILS on any hit
    2. frontmatter - parses SKILL.md's YAML with a real parser and checks that
                     name and the full description survive
  Exit 0 only when both gates pass. Run from anywhere:
    pwsh -File tools\build-pack.ps1 [-Source <skill dir>] [-Markers a,b,c]
#>
[CmdletBinding()]
param(
    [string]$Source = (Join-Path $HOME '.claude\skills\mouse-dpi'),
    # Extra personal markers to reject, on top of the built-in set. Keep the
    # owner's real identifiers OUT of this file: pass them on the command line.
    [string[]]$Markers = @()
)
$ErrorActionPreference = 'Stop'
# `pwsh -File ... -Markers a,b,c` arrives as the one string 'a,b,c'.
$Markers = @($Markers | ForEach-Object { "$_" -split ',' } | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$Dest = Split-Path -Parent $PSScriptRoot   # repo root
if (-not (Test-Path (Join-Path $Source 'SKILL.md'))) { throw "no SKILL.md under $Source" }

# Step 1 empties $Dest. The pack installers copy this file into the installed
# skill, where $Dest IS the default $Source, so stop before anything is deleted.
$sep = [IO.Path]::DirectorySeparatorChar
$from = [IO.Path]::GetFullPath((Resolve-Path $Source).ProviderPath).TrimEnd('\', '/') + $sep
$to = [IO.Path]::GetFullPath($Dest).TrimEnd('\', '/') + $sep
$same = $from.StartsWith($to, [StringComparison]::OrdinalIgnoreCase) -or $to.StartsWith($from, [StringComparison]::OrdinalIgnoreCase)
if (-not $same) {
    # A junction or symlink gives one folder two paths: does a file made in one show up in the other?
    $probe = ".same-folder-check-$PID"
    New-Item -ItemType File -Force -Path (Join-Path $PSScriptRoot $probe) | Out-Null
    try { $same = Test-Path -LiteralPath (Join-Path (Join-Path $from 'tools') $probe) }
    finally { Remove-Item -LiteralPath (Join-Path $PSScriptRoot $probe) -Force }
}
if ($same) {
    throw "source and destination are the same folder, or one is inside the other ($from -> $to); nothing was changed. Run the build-pack.ps1 of a separate clone, or pass -Source."
}

# 1. copy, excluding personal + generated files
$exclude = @('baseline.md', '__pycache__', '.git', 'tools', '.gitignore')
Get-ChildItem $Dest -Force | Where-Object { $_.Name -notin @('.git', 'tools', 'install.ps1', 'LICENSE') } | Remove-Item -Recurse -Force
Get-ChildItem $Source -Force | Where-Object { $_.Name -notin $exclude } | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $Dest -Recurse -Force   # -Path would take [ ] in a name for a wildcard
}
Get-ChildItem $Dest -Recurse -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force

# baseline.md is deliberately absent from the pack: it is the owner's personal
# data. The skill ships baseline.template.md and README tells the recipient to
# copy it. Guard against a stale copy from an earlier build:
Remove-Item (Join-Path $Dest 'baseline.md') -Force -ErrorAction SilentlyContinue

# baseline.md is ignored so a recipient who follows the README and creates their
# own baseline inside the cloned pack never commits their personal data.
@'
__pycache__/
*.pyc
baseline.md
'@ | Set-Content -Path (Join-Path $Dest '.gitignore') -Encoding UTF8

# 2. scrub gate
# UNC marker matches a real network share path (double backslash, host, share), not Python's escaped backslashes in strings
# Generic markers only. Names, usernames, emails and the machine name go in
# -Markers on the command line so this file never carries them.
# The first marker is a home folder with either slash, doubled or not (C:/Users/x, "C:\\Users\\x", /c/Users/x);
# a placeholder such as <you> or %USERNAME% passes.
$builtin = @('[\\/]Users[\\/]+[^\\/\s<>%"'']', 'Z:\\', 'D:\\', '(^|[\s"''(=])\\\\[A-Za-z0-9][A-Za-z0-9.-]*\\[A-Za-z0-9$-]+', '@gmail', '@outlook', 'Users\\[A-Za-z]+\\', 'DESKTOP-[A-Z0-9]{7}')
$all = $builtin + $Markers
# The repo's own .git (a file in a linked worktree) and tools only: the repo itself may sit below a folder named tools.
$files = @(Get-ChildItem $Dest -Recurse -File -Force | Where-Object { $_.FullName.Substring($to.Length) -notmatch '^(\.git|tools)([\\/]|$)' })
if ($files.Count -eq 0) { "SCRUB GATE FAIL: found no file to scan in $Dest"; exit 1 }
# Every marker by the rules of this system and by the general ones: on a Turkish system I is not the capital of i.
$thread = [Threading.Thread]::CurrentThread
$cultures = $thread.CurrentCulture, [Globalization.CultureInfo]::InvariantCulture
$strict = New-Object Text.UTF8Encoding $false, $true  # throws at a byte that is not UTF-8
$hits = @()
try {
    foreach ($f in $files) {
        # Select-String finds no marker in a file whose encoding it does not recognise, so each has to be UTF-8. Checked on
        # the bytes: ReadAllText lets wrong ones pass behind a byte order mark and, in 5.1, at the end of the file.
        try {
            if ($strict.GetString([IO.File]::ReadAllBytes($f.FullName)).Contains([string][char]0)) { throw 'It has NUL characters, as UTF-16 text has.' }
        } catch { $hits += "{0}: not checked, save it as UTF-8 text first. {1}" -f $f.FullName.Replace($Dest, '.'), $_.Exception.GetBaseException().Message }
        foreach ($m in $all) {
            $h = foreach ($c in $cultures) {
                $thread.CurrentCulture = $c
                Select-String -LiteralPath $f.FullName -Pattern $m -CaseSensitive:$false -ErrorAction Stop
            }
            if ($h) { $hits += $h | Sort-Object LineNumber -Unique | ForEach-Object { "{0}:{1} [{2}] {3}" -f $_.Path.Replace($Dest, '.'), $_.LineNumber, $m, $_.Line.Trim().Substring(0, [Math]::Min(100, $_.Line.Trim().Length)) } }
        }
    }
} finally { $thread.CurrentCulture = $cultures[0] }
if ($hits) { "SCRUB GATE FAIL:"; $hits | ForEach-Object { "  $_" }; exit 1 } else { "SCRUB GATE PASS ($($files.Count) files, $($all.Count) markers)" }

# 3. frontmatter gate (real YAML parser via uv, PYTHONUTF8 so dashes never crash it)
$env:PYTHONUTF8 = '1'
$py = @'
import re, sys, yaml, pathlib
p = pathlib.Path(sys.argv[1])
text = p.read_text(encoding="utf-8")
m = re.match(r"---[ \t]*\n(.*?\n)---[ \t]*\n", text, re.S)
assert m, "no frontmatter"
block = m.group(1)
fm = yaml.safe_load(block)
name, desc = fm.get("name"), fm.get("description")
assert name == "mouse-dpi", f"name parsed as {name!r}"
assert isinstance(desc, str) and len(desc) > 200, f"description parsed short/empty: {desc!r}"
# the parser must have kept the whole description: rebuild the raw text (plain
# scalar or a > / | block, with indented continuation lines) and compare with
# whitespace folded, so a stray ': ' or ' #' cannot hide a cut. A quoted scalar
# needs no check: YAML rejects stray text after the closing quote.
lines = block.splitlines()
i = next(n for n, l in enumerate(lines) if l.startswith("description:"))
first = lines[i].split(":", 1)[1].strip()
body = [] if first[:1] in (">", "|") else [first]
for l in lines[i + 1:]:
    if l.strip() == "" or l.startswith((" ", "\t")):
        body.append(l.strip())
    else:
        break
raw = desc if first[:1] in ('"', "'") else " ".join(body)
norm = lambda s: " ".join(s.split())
assert norm(desc) == norm(raw), f"description truncated by YAML parsing: parsed {len(norm(desc))} vs raw {len(norm(raw))} chars"
print(f"FRONTMATTER GATE PASS: name={name} description={len(desc)} chars")
'@
$py | uv run --no-project --with pyyaml python - (Join-Path $Dest 'SKILL.md')
if ($LASTEXITCODE -ne 0) { "FRONTMATTER GATE FAIL"; exit 1 }
"pack built at $Dest"
