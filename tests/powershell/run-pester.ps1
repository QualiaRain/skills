# Runs every *.Tests.ps1 in this folder under Pester 5 and exits 1 on any failed test or block.
# CI runs it twice on windows-latest: once under Windows PowerShell 5.1, once under PowerShell 7.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File tests/powershell/run-pester.ps1
#   pwsh -NoProfile -File tests/powershell/run-pester.ps1
#
# Windows PowerShell 5.1 also ships the inbox Pester 3.4, whose syntax these tests do not use, so the
# import below insists on 5.x. Pester 6 has breaking changes.
$ErrorActionPreference = 'Stop'
if (-not (Get-Module -ListAvailable Pester | Where-Object { $_.Version -ge [version]'5.3.0' -and $_.Version -lt [version]'6.0.0' })) {
    Write-Host 'Pester 5.3+ not found; installing it for the current user.'
    if ($PSVersionTable.PSVersion.Major -lt 6) { Install-PackageProvider -Name NuGet -MinimumVersion 2.8.5.201 -Force -Scope CurrentUser | Out-Null }
    Install-Module Pester -MinimumVersion 5.3.0 -MaximumVersion 5.99.99 -Scope CurrentUser -Force -SkipPublisherCheck
}
Import-Module Pester -MinimumVersion 5.3.0 -MaximumVersion 5.99.99 -Force
Write-Host ("PowerShell {0} ({1}), Pester {2}" -f $PSVersionTable.PSVersion, $PSVersionTable.PSEdition, (Get-Module Pester).Version)

$cfg = New-PesterConfiguration
$cfg.Run.Path = $PSScriptRoot
$cfg.Run.PassThru = $true
$cfg.Output.Verbosity = 'Detailed'
$r = Invoke-Pester -Configuration $cfg
Write-Host ("RESULT: {0} tests, {1} passed, {2} failed, {3} skipped, {4} failed blocks, {5} failed containers" -f `
    $r.TotalCount, $r.PassedCount, $r.FailedCount, $r.SkippedCount, $r.FailedBlocksCount, $r.FailedContainersCount)
if ($r.Result -ne 'Passed' -or $r.FailedCount -gt 0) { exit 1 }
exit 0
