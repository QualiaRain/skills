# Builds dist\<skill>.zip for every folder under .\skills\, with the skill folder as the ZIP root
# (the layout claude.ai / Cowork expect under Customize > Skills > Upload a skill).
# Skips caches and personal state (same list as zip-skills.sh). Entry names use forward slashes
# so the archive reads correctly on any platform.
$ErrorActionPreference = 'Stop'  # a ZIP that could not be written must not be announced as built
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$src = Join-Path $PSScriptRoot "skills"
$dist = Join-Path $PSScriptRoot "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
$skipDirs = @('__pycache__', '.pytest_cache')
$skipFiles = @('*.pyc', '.DS_Store', 'Thumbs.db', 'baseline.md')
foreach ($d in Get-ChildItem -LiteralPath $src -Directory) {
  $zip = Join-Path $dist ($d.Name + ".zip")
  # Built under another name: closing it after an error writes a valid archive with files missing.
  $part = "$zip.part"
  foreach ($old in $zip, $part) { if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old } }
  $archive = [System.IO.Compression.ZipFile]::Open($part, [System.IO.Compression.ZipArchiveMode]::Create)
  try {
    foreach ($f in Get-ChildItem -LiteralPath $d.FullName -Recurse -File -Force) {
      $rel = $f.FullName.Substring($d.FullName.Length).TrimStart('\', '/')
      $parts = $rel -split '[\\/]'
      if ($parts | Where-Object { $skipDirs -contains $_ }) { continue }
      if ($skipFiles | Where-Object { $f.Name -like $_ }) { continue }
      $entry = ($d.Name + '/' + ($parts -join '/'))
      [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($archive, $f.FullName, $entry, [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
    }
  } finally { $archive.Dispose() }
  Move-Item -LiteralPath $part $zip
  Write-Host "built $zip"
}
