# Pester 5 tests for the read-only probes display_history.ps1 and display_text_color.ps1
# (skills/windows-display-fault-triage/scripts). Every system reader they call is mocked or stubbed,
# so no CIM, registry, event log, PnP, scheduled-task or dxdiag call is made. Get-PnpDevice,
# Get-ScheduledTask and Get-AppxPackage are replaced by global stub functions rather than Pester
# mocks: their modules do not always load cleanly under PowerShell 7, and a function shadows them.

BeforeAll {
    $scriptsDir = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts')).Path
    $displayHistory = Join-Path $scriptsDir 'display_history.ps1'
    $displayTextColor = Join-Path $scriptsDir 'display_text_color.ps1'
    function global:Get-PnpDevice { }
    function global:Get-ScheduledTask { }
    function global:Get-ScheduledTaskInfo { }
    function global:Get-AppxPackage { }
    # As on a system set to that language and region.
    function Invoke-InCulture([string]$Name, [scriptblock]$Script) {
        $thread = [Threading.Thread]::CurrentThread
        $before = $thread.CurrentCulture
        $thread.CurrentCulture = $Name
        try { & $Script } finally { $thread.CurrentCulture = $before }
    }
    $when = [datetime]'2027-01-02T03:04:05'
}

AfterAll {
    Remove-Item Function:\Get-PnpDevice, Function:\Get-ScheduledTask, Function:\Get-ScheduledTaskInfo, Function:\Get-AppxPackage -ErrorAction SilentlyContinue
}

Describe 'display_history.ps1' {
    BeforeAll {
        Mock Get-CimInstance {}
        Mock Get-ChildItem {}
        Mock Get-ItemProperty {}
        Mock Get-WinEvent {}
        # Fake dxdiag: write a report with a Display Devices section where the script asked for it.
        Mock Start-Process {
            $joined = @($ArgumentList) -join ' '
            $path = [regex]::Match($joined, '/t "([^"]+)"').Groups[1].Value
            $report = @(
                '------------------', 'System Information', '------------------', 'Machine name: X',
                '---------------', 'Display Devices', '---------------', '           Card name: FAKE GPU 9000', '      Current Mode: 2560 x 1440 (32 bit) (240Hz)',
                '-------------', 'Sound Devices', '-------------', '            Description: FAKE SPEAKERS'
            ) -join "`r`n"
            Set-Content -LiteralPath $path -Value $report -Encoding ASCII
            $proc = [pscustomobject]@{}
            $proc | Add-Member -MemberType ScriptMethod -Name WaitForExit -Value { param($ms) $true }
            $proc
        }
    }

    It '-OutDir is mandatory' {
        $p = (Get-Command $displayHistory).Parameters['OutDir']
        @($p.Attributes | Where-Object { $_ -is [System.Management.Automation.ParameterAttribute] -and $_.Mandatory }).Count | Should -Be 1
    }

    It '-SkipDxdiag runs no dxdiag and still prints every section' {
        $dir = Join-Path $TestDrive 'skip'
        $out = & $displayHistory -OutDir $dir -SkipDxdiag | Out-String
        Should -Invoke Start-Process -Times 0 -Exactly
        Test-Path $dir | Should -BeTrue
        $out | Should -Match '== ICC profile associations =='
        $out | Should -Match '== Recent monitor/display driver installs'
        $out | Should -Not -Match 'dxdiag Display Devices section'
    }

    It 'extracts only the Display Devices section from the dxdiag report' {
        $dir = Join-Path $TestDrive 'dx'
        $out = & $displayHistory -OutDir $dir | Out-String
        Should -Invoke Start-Process -Times 1 -Exactly
        $out | Should -Match 'Card name: FAKE GPU 9000'
        $out | Should -Match '240Hz'
        $out | Should -Not -Match 'FAKE SPEAKERS'
        $out | Should -Not -Match 'Machine name'
    }

    # Turkish has to come first: PowerShell keeps the pattern of a -match as the first culture that used it made it.
    It 'writes the same dates and finds the same drivers on every system: <Culture>' -ForEach @(@{ Culture = 'tr-TR' }, @{ Culture = 'th-TH' }) {
        Mock Get-ChildItem { [pscustomobject]@{ Name = 'panel.icm'; Length = 1; LastWriteTime = $when } } -ParameterFilter { "$Path" -like '*\spool\drivers\color' }
        Mock Get-WinEvent { [pscustomobject]@{ TimeCreated = $when; Id = 1; Message = 'NVIDIA' } }
        Mock Get-CimInstance { [pscustomobject]@{ Name = 'GPU'; DriverDate = $when } } -ParameterFilter { $ClassName -eq 'Win32_VideoController' }
        function Get-ScheduledTask { [pscustomobject]@{ TaskName = 'loader'; State = 'Ready' } }
        function Get-ScheduledTaskInfo { [pscustomobject]@{ LastRunTime = $when; LastTaskResult = 0 } }
        $out = Invoke-InCulture $Culture { & $displayHistory -OutDir (Join-Path $TestDrive 'dates') -SkipDxdiag | Out-String }
        $out | Should -Match '2027-01-02.03:04\S* .*panel\.icm'
        $out | Should -Match 'loader: Ready last=2027-01-02.03:04:05 '
        $out | Should -Match 'DriverDate +: 2027-01-02.03:04:05'
        [regex]::Matches($out, '2027-01-02.03:04:05 id 1 NVIDIA').Count | Should -Be 2
    }

    It 'stops a dxdiag that outlives the 90 s wait and says so' {
        $global:dxKilled = $false
        Mock Start-Process {
            $proc = [pscustomobject]@{}
            $proc | Add-Member -MemberType ScriptMethod -Name WaitForExit -Value { param($ms) $false }
            $proc | Add-Member -MemberType ScriptMethod -Name Kill -Value { $global:dxKilled = $true }
            $proc
        }
        $out = & $displayHistory -OutDir (Join-Path $TestDrive 'slow') | Out-String
        $killed = $global:dxKilled
        Remove-Variable dxKilled -Scope Global
        $killed | Should -BeTrue
        $out | Should -Match 'dxdiag did not finish within 90 s'
        $out | Should -Not -Match 'produced no file'
    }
}

Describe 'display_text_color.ps1' {
    BeforeAll {
        Mock Get-ChildItem {}
        Mock Get-Process {}
        Mock Get-WinEvent {}
        Mock Get-CimInstance { [pscustomobject]@{ LastBootUpTime = (Get-Date).AddHours(-1) } }
    }

    It 'runs with nothing configured and reports the night light key as absent' {
        Mock Get-ItemProperty {}
        $out = & $displayTextColor | Out-String
        $out | Should -Match '== ClearType / font smoothing'
        $out | Should -Match 'no state key \(never configured\)'
        $out | Should -Match '== Processes that commonly alter desktop colour/gamma =='
    }

    It 'explains FontSmoothingOrientation <value> with the Windows values (0=BGR, 1=RGB)' -TestCases @(@{ value = 0 }, @{ value = 1 }) {
        param($value)
        Mock Get-ItemProperty {}
        Mock Get-ItemProperty -ParameterFilter { "$Path" -eq 'HKCU:\Control Panel\Desktop' } -MockWith {
            [pscustomobject]@{ FontSmoothing = '2'; FontSmoothingType = 2; FontSmoothingOrientation = $value }
        }
        $out = & $displayTextColor | Out-String
        $out | Should -Match "FontSmoothingOrientation=$value \(0=BGR, 1=RGB\)"
        $out | Should -Match 'FontSmoothing=2 \(2=on\)  FontSmoothingType=2 \(1=standard/grayscale, 2=ClearType\)'
    }

    It 'writes the same dates and finds the same programs on every system: <Culture>' -ForEach @(@{ Culture = 'tr-TR' }, @{ Culture = 'th-TH' }) {
        Mock Get-ItemProperty {}
        Mock Get-ChildItem { [pscustomobject]@{ Name = 'nvdrsdb0.bin'; Length = 1; LastWriteTime = $when } } -ParameterFilter { "$Path" -like '*\Drs' }
        Mock Get-Process { [pscustomobject]@{ Name = 'Iris'; Id = 4321; StartTime = $when } }
        function Get-ScheduledTask { [pscustomobject]@{ TaskName = 'NVIDIA X'; TaskPath = '\'; State = 'Ready'; Actions = @() } }
        function Get-ScheduledTaskInfo { [pscustomobject]@{ LastRunTime = $when; LastTaskResult = 0 } }
        $out = Invoke-InCulture $Culture { & $displayTextColor | Out-String }
        $out | Should -Match '2027-01-02.03:04:05 .*nvdrsdb0\.bin'
        $out | Should -Match 'NVIDIA X.*2027-01-02.03:04:05'
        $out | Should -Match 'Iris +4321 +2027-01-02.03:04:05'
    }

    It 'prints the night light state byte from the CloudStore blob' {
        Mock Get-ItemProperty {}
        Mock Get-ItemProperty -ParameterFilter { "$Path" -like '*bluelightreductionstate*' } -MockWith {
            $data = New-Object 'byte[]' 40
            $data[18] = 0x15
            [pscustomobject]@{ Data = $data }
        }
        $out = & $displayTextColor | Out-String
        $out | Should -Match 'bytes=40 hex\[0\.\.30\]='
        $out | Should -Match 'byte\[18\]=0x15'
    }
}
