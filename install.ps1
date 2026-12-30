# Copies each skill folder under .\skills\ into ~/.claude/skills/. Idempotent: existing folders are skipped (use -Force to replace them).
# -Force deletes the installed folder first, so the new copy replaces it instead of nesting inside it.
# Personal state files a skill writes into its own folder (mouse-dpi's baseline.md) are kept across -Force.
param([switch]$Force)
$src = Join-Path $PSScriptRoot "skills"
$dst = Join-Path $HOME ".claude\skills"
New-Item -ItemType Directory -Force $dst | Out-Null
$n = 0; $skipped = @()
$preserve = @('baseline.md')
foreach ($d in Get-ChildItem $src -Directory) {
  $target = Join-Path $dst $d.Name
  $keep = @{}
  if (Test-Path $target) {
    if (-not $Force) { $skipped += $d.Name; continue }
    foreach ($k in $preserve) { $kp = Join-Path $target $k; if (Test-Path $kp) { $keep[$k] = [IO.File]::ReadAllBytes($kp) } }
    Remove-Item $target -Recurse -Force
  }
  Copy-Item $d.FullName $target -Recurse
  foreach ($k in $keep.Keys) { [IO.File]::WriteAllBytes((Join-Path $target $k), $keep[$k]) }
  Get-ChildItem $target -Recurse -Force -Directory -Include '__pycache__', '.pytest_cache' | Remove-Item -Recurse -Force
  $n++
}
Write-Host "Installed $n skill(s) into $dst"
if ($skipped) { Write-Host "Skipped (already present, use -Force to replace): $($skipped -join ', ')" }
