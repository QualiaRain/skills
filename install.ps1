# Copies each skill folder under .\skills\ into ~/.claude/skills/. Idempotent: existing folders are skipped (use -Force to replace them).
# -Force replaces the installed folder instead of nesting the new copy inside it.
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across -Force.
# The new copy is staged beside the old one and swapped in only once it is complete, so a failed copy
# or a locked file leaves the installed skill (and its baseline.md) as it was.
param([switch]$Force)
$ErrorActionPreference = 'Stop'
$src = Join-Path $PSScriptRoot "skills"
$dst = Join-Path $HOME ".claude\skills"
New-Item -ItemType Directory -Force $dst | Out-Null
$n = 0; $skipped = @(); $failed = @()
$preserve = @('baseline.md')
foreach ($d in Get-ChildItem $src -Directory) {
  $target = Join-Path $dst $d.Name
  if ((Test-Path $target) -and -not $Force) { $skipped += $d.Name; continue }
  $stage = Join-Path $dst ('.' + $d.Name + '.installing')
  $removing = $false
  try {
    # A stage left by an earlier failed run may hold the only copy of baseline.md: move it aside
    # (never delete it) and take kept files from it when the installed folder no longer has them.
    $prev = $null
    if (Test-Path $stage) {
      $prev = $stage + '.prev-' + (Get-Date -Format 'yyyyMMddHHmmss')
      Move-Item $stage $prev
    }
    Copy-Item $d.FullName $stage -Recurse
    Get-ChildItem $stage -Recurse -Force -Directory -Include '__pycache__', '.pytest_cache' | Remove-Item -Recurse -Force
    foreach ($k in $preserve) {
      foreach ($from in @($target, $prev)) {
        if ($from -and (Test-Path (Join-Path $from $k))) { Copy-Item (Join-Path $from $k) (Join-Path $stage $k) -Force; break }
      }
    }
    if ($prev) { Write-Host "$($d.Name): an earlier unfinished install was moved to $prev (delete it once the new copy works)." }
    $removing = $true
    if (Test-Path $target) { Remove-Item $target -Recurse -Force }
    Move-Item $stage $target
    $n++
  } catch {
    $failed += $d.Name
    if ($removing) {
      # The old folder may be half deleted; the staged copy holds the new files and the kept baseline.md.
      Write-Warning "$($d.Name): could not replace $target ($($_.Exception.Message)). The complete new copy, with your baseline.md, is in $stage. Close any program using files in $target, then run again."
    } else {
      Write-Warning "$($d.Name): not replaced ($($_.Exception.Message)); the installed copy is unchanged."
      if (Test-Path $stage) { Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue }
    }
  }
}
Write-Host "Installed $n skill(s) into $dst"
if ($skipped) { Write-Host "Skipped (already present, use -Force to replace): $($skipped -join ', ')" }
if ($failed) { Write-Host "Failed: $($failed -join ', ')"; exit 1 }
