# Copies each skill folder under .\skills\ into ~/.claude/skills/. Idempotent: existing folders are skipped (use -Force to replace them).
# -Force replaces the installed folder instead of nesting the new copy inside it.
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across -Force.
# A replaced folder is moved to .installing\replaced-<time>\, not deleted: it may hold rows that were added
# to a file the pack ships (games.md), or be a skill of your own that only shares the name.
# The new copy is built first and swapped in only once it is complete, so a failed run (a full disk, a
# file in use) leaves the installed skill as it was.
param([switch]$Force)
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot "skills"
$dst = Join-Path $HOME ".claude\skills"
# New copies are built here. Claude Code loads every folder directly under skills\, even a hidden one,
# but looks no deeper, so an unfinished copy in here is never picked up as a second copy of the skill.
$work = Join-Path $dst '.installing'
# UTC: local time jumps back when summer time ends, and the newest must sort first.
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfff')
$replaced = Join-Path $work "replaced-$stamp"
New-Item -ItemType Directory -Force $dst | Out-Null
# A link or junction gives one folder two paths: does a file made in one show up in the other?
$probe = ".same-folder-check-$PID"
New-Item -ItemType File -Force (Join-Path $dst $probe) | Out-Null
try { $same = Test-Path -LiteralPath (Join-Path $src $probe) } finally { Remove-Item (Join-Path $dst $probe) -Force }
if ($same) { Write-Host "$dst is the skills folder of this clone, so there is nothing to install."; exit 0 }
$n = 0; $skipped = @(); $failed = @()
$preserve = @('baseline.md')
foreach ($d in Get-ChildItem -LiteralPath $src -Directory) {  # literal: a [ ] in the path is no wildcard
  $target = Join-Path $dst $d.Name
  $was = Join-Path $replaced $d.Name
  if ((Test-Path $target) -and -not $Force) { $skipped += $d.Name; continue }
  $stage = Join-Path $work $d.Name
  $building = $false; $swapping = $false
  try {
    New-Item -ItemType Directory -Force $work | Out-Null
    # What failed runs left behind, newest first. The previous version of this script kept its copies in
    # the last two places.
    $left = @(Get-ChildItem $work -Directory -Filter "$($d.Name).prev-*" | Sort-Object Name -Descending) +
            @(Get-ChildItem $dst -Directory -Force -Filter ".$($d.Name).installing") +
            @(Get-ChildItem $dst -Directory -Force -Filter ".$($d.Name).installing.prev-*" | Sort-Object Name -Descending)
    # The last run's stage may hold the only baseline.md. Set it aside, never delete it, under a name every
    # later run searches until one succeeds.
    if (Test-Path $stage) {
      Move-Item $stage "$stage.prev-$stamp"
      $left = @(Get-Item "$stage.prev-$stamp") + $left
    }
    $building = $true
    Copy-Item -LiteralPath $d.FullName $stage -Recurse
    Get-ChildItem $stage -Recurse -Force -Directory -Include '__pycache__', '.pytest_cache' | Remove-Item -Recurse -Force
    foreach ($k in $preserve) {
      # The installed copy, or else the newest leftover that has the file.
      foreach ($from in @($target) + @($left | ForEach-Object { $_.FullName })) {
        if (-not (Test-Path (Join-Path $from $k))) { continue }
        # Copied under another name first, so a run cut off here can't leave half a file for the next one to use.
        Copy-Item (Join-Path $from $k) (Join-Path $stage "$k.part")
        Move-Item (Join-Path $stage "$k.part") (Join-Path $stage $k) -Force
        if ($from -ne $target) { Write-Host "$($d.Name): $k was missing, so it was taken from an earlier unfinished install." }
        break
      }
    }
    if (Test-Path $target) {
      New-Item -ItemType Directory -Force $replaced | Out-Null
      # Not Move-Item: with a file in the folder open, that copies and deletes one file after another and
      # stops halfway. This is a plain rename, which happens as a whole or not at all.
      [IO.Directory]::Move($target, $was)
    }
    $swapping = $true  # from here on, what is at $target is the new copy, or part of it
    Move-Item $stage $target
    $n++
  } catch {
    $failed += $d.Name
    $why = $_.Exception.Message
    $state = 'nothing was changed'
    if ($swapping) {
      try {
        if (Test-Path $target) { Remove-Item $target -Recurse -Force }
        if (Test-Path $was) { [IO.Directory]::Move($was, $target) }
      } catch {
        $state = "$target is incomplete, so delete it before you run this again"
        if (Test-Path $was) { $state += " (the copy you had is in $was)" }
      }
    }
    Write-Warning "$($d.Name): not installed ($why); $state. Close any program using files in $target or fix the problem, then run the same command again."
    # Only a stage this run started: one it could not set aside may hold the only baseline.md.
    if ($building -and (Test-Path $stage)) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
    continue
  }
  # Everything worth keeping is in place. Rename the leftovers so they are not searched again:
  # otherwise a baseline.md you delete later would come back on the next -Force.
  $i = 0
  foreach ($p in $left) {
    $i++
    $old = Join-Path $work "$($d.Name).old-$stamp-$i"
    try { [IO.Directory]::Move($p.FullName, $old) } catch { $old = $p.FullName }
    $note = 'delete it once the new copy works'
    foreach ($k in $preserve) {
      if (-not (Test-Path (Join-Path $old $k))) { continue }
      # Not Get-FileHash: it failed in Windows PowerShell 5.1 started from PowerShell 7, which is how CI runs it.
      try { $same = (Get-Content (Join-Path $old $k) -Raw) -ceq (Get-Content (Join-Path $target $k) -Raw) } catch { $same = $false }
      if (-not $same) { $note = "its $k is not the same as the installed one, so check it before you delete it" }
    }
    Write-Host "$($d.Name): an earlier unfinished install is in $old ($note)."
  }
}
foreach ($p in $replaced, $work) {  # only if nothing is left in it
  if ((Test-Path $p) -and -not (Get-ChildItem $p -Force)) { Remove-Item $p -Force -ErrorAction SilentlyContinue }
}
Write-Host "Installed $n skill(s) into $dst"
if (Test-Path $replaced) { Write-Host "The folders they replaced are in $replaced (delete it once you have copied over anything you added to them)" }
if ($skipped) { Write-Host "Skipped (already present, use -Force to replace): $($skipped -join ', ')" }
if ($failed) { Write-Host "Failed: $($failed -join ', ')"; exit 1 }
