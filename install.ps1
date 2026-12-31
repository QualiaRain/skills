# Copies each skill folder under .\skills\ into ~/.claude/skills/. Idempotent: existing folders are skipped (use -Force to replace them).
# -Force replaces the installed folder instead of nesting the new copy inside it.
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across -Force.
# The new copy is built first and swapped in only once it is complete, so a failed copy leaves the
# installed skill as it was. If a file in use stops the swap halfway, the new copy and baseline.md stay
# in .installing\, and the next run picks baseline.md up from there.
param([switch]$Force)
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot "skills"
$dst = Join-Path $HOME ".claude\skills"
# New copies are built here. Claude Code loads every folder directly under skills\, even a hidden one,
# but looks no deeper, so an unfinished copy in here is never picked up as a second copy of the skill.
$work = Join-Path $dst '.installing'
# UTC: local time jumps back when summer time ends, and the newest must sort first.
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddHHmmssfff')
New-Item -ItemType Directory -Force $dst | Out-Null
$n = 0; $skipped = @(); $failed = @()
$preserve = @('baseline.md')
foreach ($d in Get-ChildItem $src -Directory) {
  $target = Join-Path $dst $d.Name
  if ((Test-Path $target) -and -not $Force) { $skipped += $d.Name; continue }
  $stage = Join-Path $work $d.Name
  $building = $false; $removing = $false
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
    Copy-Item $d.FullName $stage -Recurse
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
    $removing = $true
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    Move-Item $stage $target
    $n++
  } catch {
    $failed += $d.Name
    if ($removing) {
      # The old folder may be half deleted; the staged copy holds the new files and the kept baseline.md.
      Write-Warning "$($d.Name): could not replace $target ($($_.Exception.Message)). The complete new copy (with your baseline.md, if you had one) is in $stage. Close any program using files in $target, then run the same command again."
    } else {
      Write-Warning "$($d.Name): not replaced ($($_.Exception.Message)); the installed copy is unchanged. Fix the problem, then run the same command again."
      # Only a stage this run started: one it could not set aside may hold the only baseline.md.
      if ($building -and (Test-Path $stage)) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
    }
    continue
  }
  # Everything worth keeping is in place. Rename the leftovers so they are not searched again:
  # otherwise a baseline.md you delete later would come back on the next -Force.
  $i = 0
  foreach ($p in $left) {
    $i++
    $old = Join-Path $work "$($d.Name).old-$stamp-$i"
    try { Move-Item $p.FullName $old } catch { $old = $p.FullName }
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
if ((Test-Path $work) -and -not (Get-ChildItem $work -Force)) { Remove-Item $work -Force -ErrorAction SilentlyContinue }
Write-Host "Installed $n skill(s) into $dst"
if ($skipped) { Write-Host "Skipped (already present, use -Force to replace): $($skipped -join ', ')" }
if ($failed) { Write-Host "Failed: $($failed -join ', ')"; exit 1 }
