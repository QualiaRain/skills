<#
.SYNOPSIS
  Install the mouse-dpi skill into your Claude Code skills folder.

.DESCRIPTION
  Idempotent: copies this folder to ~/.claude/skills/mouse-dpi (creating it or
  refreshing it), skipping the repo's own .git and tools folders. Changes no
  settings, no hooks, no permissions; Claude Code picks the skill up on its
  next session start. Re-run any time to update after a git pull; a baseline.md
  already in the installed copy is kept. Of games.md and sens_calc.py, to which
  sessions add games, an old one that differs is kept next to the new one.

  Requirements the skill itself needs: Windows 10/11, Python 3.11+, and uv
  (https://docs.astral.sh/uv/) for the one script that needs a package.
  Nothing here runs on its own; read it before you run it.
#>
[CmdletBinding()]
param([string]$Target = (Join-Path $HOME '.claude\skills\mouse-dpi'))
$ErrorActionPreference = 'Stop'
$src = $PSScriptRoot
if (-not (Test-Path -LiteralPath (Join-Path $src 'SKILL.md'))) { throw "run this from the mouse-dpi folder (SKILL.md not found next to install.ps1)" }
New-Item -ItemType Directory -Force -Path $Target | Out-Null
$skip = @('.git', 'tools', 'install.ps1')
# The installed baseline.md is the live one: sessions append to it. Never replace it.
if (Test-Path -LiteralPath (Join-Path $Target 'baseline.md')) { $skip += 'baseline.md' }
foreach ($f in 'games.md', 'scripts\sens_calc.py') {
    $mine = Join-Path $Target $f
    if ((Test-Path -LiteralPath $mine) -and (Get-Content -LiteralPath $mine -Raw) -cne (Get-Content -LiteralPath (Join-Path $src $f) -Raw)) {
        $old = "$mine.old-$([DateTime]::UtcNow.ToString('yyyyMMddHHmmss'))"
        Copy-Item -LiteralPath $mine -Destination $old
        "$f was not the same as the new one. The old one is kept as $old - copy over what you added to it"
    }
}
Get-ChildItem -LiteralPath $src -Force | Where-Object { $_.Name -notin $skip } | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $Target -Recurse -Force
}
"installed to $Target"
"next: start a new Claude Code session and ask it: what dpi am I on?"
$exe = if ($PSVersionTable.PSEdition -eq 'Core') { 'pwsh -NoProfile' } else { 'powershell -NoProfile -ExecutionPolicy Bypass' }
"verify: $exe -File `"$Target\scripts\smoke.ps1`""
