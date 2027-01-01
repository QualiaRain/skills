# Pester 5 tests for skills/pc-health-sweep/scripts/collect.ps1: the redaction layer, the config
# fail-closed path, and Section's redact-before-write. The script is dot-sourced, which stops at its
# guard with only the functions defined: no sweep runs, no CIM, event log or registry call is made.
# All names below are made up.

BeforeAll {
    $script:collect = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\pc-health-sweep\scripts\collect.ps1')).Path
    . $script:collect
    function New-TestRules {
        param($Config, [string[]]$RedactDirs, [string]$UserName = 'jdoe', [string]$ComputerName = 'JDOE-DESKTOP', [string]$UserDomain = 'CORP')
        New-RedactionRules -Config $Config -RedactDirs $RedactDirs -HomeDir "C:\Users\$UserName" -UserProfile "C:\Users\$UserName" `
            -UserName $UserName -ComputerName $ComputerName -UserDomain $UserDomain
    }
}

Describe 'collect.ps1 dot-source guard' {
    It 'defines the redaction functions without running the sweep' {
        Get-Command Redact, New-RedactionRules, Read-RedactionConfig, Section, Trunc -CommandType Function | Should -HaveCount 5
    }
}

Describe 'Redact: built-in layer (profile path, user, host, domain)' {
    BeforeAll { $rules = New-TestRules }

    It 'replaces every private token, in any case and either slash direction' {
        $text = @(
            'C:\Users\jdoe\AppData\Local\Temp\x.log',
            'c:/users/JDOE/Documents/report.txt',
            'user jdoe signed in on JDOE-DESKTOP',
            'CORP\jdoe logon',
            'computer=jdoe-desktop domain=corp'
        ) -join "`n"
        $out = Redact $text $rules
        $out | Should -Not -Match '(?i)jdoe'
        $out | Should -Not -Match '(?i)(?<![A-Za-z0-9])corp(?![A-Za-z0-9])'
        $out | Should -Match ([regex]::Escape('%USERPROFILE%\AppData\Local\Temp\x.log'))
        $out | Should -Match ([regex]::Escape('%USERPROFILE%/Documents/report.txt'))
        $out | Should -Match ([regex]::Escape('[DOMAIN]\[USER] logon'))
    }

    It 'replaces a host named after its user as [HOST], not [USER]-DESKTOP' {
        $out = Redact 'on JDOE-DESKTOP now' $rules
        $out | Should -Be 'on [HOST] now'
    }

    It 'leaves a name inside a longer word alone' {
        Redact 'jdoesmith and corporate' $rules | Should -Be 'jdoesmith and corporate'
    }

    It 'does not redact a 2-letter user name as a bare word, but still redacts the profile path' {
        $r = New-TestRules -UserName 'al' -ComputerName 'BOX1' -UserDomain 'BOX1'
        $out = Redact 'also all; al; C:\Users\al\Desktop' $r
        $out | Should -Be 'also all; al; %USERPROFILE%\Desktop'
    }

    It 'returns null and empty input unchanged' {
        Redact '' $rules | Should -Be ''
        Redact $null $rules | Should -BeNullOrEmpty
    }
}

Describe 'Redact: fenced folders (-RedactDirs and fenced_dirs)' {
    It 'replaces a fenced folder and everything under it, either slash, any case' {
        $r = New-TestRules -RedactDirs 'D:/Clients/Acme'
        $out = Redact 'open D:\Clients\Acme\contract 2.pdf and d:/clients/ACME/notes.txt' $r
        $out | Should -Be 'open [FENCED] 2.pdf and [FENCED]'
    }

    It 'replaces the fenced leaf name in path context only' {
        $r = New-TestRules -RedactDirs 'D:/Clients/Acme'
        Redact 'copy in E:\backup\Acme\x.zip' $r | Should -Be 'copy in E:\backup\[FENCED-NAME]\x.zip'
        Redact 'Acme column stays' $r | Should -Be 'Acme column stays'
    }

    It 'expands ~ to the home folder, and the fenced pattern wins over %USERPROFILE%' {
        $r = New-TestRules -RedactDirs '~/Private'
        Redact 'C:\Users\jdoe\Private\diary.txt and C:\Users\jdoe\Music' $r | Should -Be '[FENCED] and %USERPROFILE%\Music'
    }

    It 'merges fenced_dirs from the config with -RedactDirs' {
        $cfg = [pscustomobject]@{ fenced_dirs = @('C:/Secret') }
        $r = New-TestRules -Config $cfg -RedactDirs 'D:/Other'
        Redact 'C:\Secret\a D:\Other\b' $r | Should -Be '[FENCED] [FENCED]'
    }
}

Describe 'New-RedactionRules: fenced_drives normalisation' {
    It 'normalises <Entry> to drive letter X' -ForEach @(
        @{ Entry = 'x' }, @{ Entry = 'X:' }, @{ Entry = 'x:\' }, @{ Entry = ' X:/ ' }
    ) {
        $r = New-TestRules -Config ([pscustomobject]@{ fenced_drives = @($Entry) })
        @($r.ExcludedLetters) | Should -Be @('X')
        Redact 'X:\media\film.mkv size' $r | Should -Be '[FENCED] size'
        Redact 'volume X: is full' $r | Should -Be 'volume [FENCED] is full'
        # The normalisation exists so a bare X cannot redact every standalone letter X.
        Redact 'X marks the box' $r | Should -Be 'X marks the box'
    }

    It 'throws on an entry that is not a drive letter: <Entry>' -ForEach @(
        @{ Entry = 'XY' }, @{ Entry = '1:' }, @{ Entry = 'C:\Users' }
    ) {
        { New-TestRules -Config ([pscustomobject]@{ fenced_drives = @($Entry) }) } | Should -Throw '*is not a drive letter*'
    }

    It 'has no excluded letters when no drive is fenced' {
        @((New-TestRules).ExcludedLetters).Count | Should -Be 0
    }
}

Describe 'Read-RedactionConfig (fail closed)' {
    BeforeAll { Mock Write-Host {} }

    It 'returns nothing when the config file does not exist' {
        Read-RedactionConfig (Join-Path $TestDrive 'absent.json') | Should -BeNullOrEmpty
    }

    It 'throws when the config file exists but is not JSON' {
        $p = Join-Path $TestDrive 'broken.json'
        Set-Content -Path $p -Value '{ fenced_dirs: [' -Encoding ASCII
        { Read-RedactionConfig $p } | Should -Throw '*refusing to run*'
    }

    It 'parses a valid config' {
        $p = Join-Path $TestDrive 'ok.json'
        Set-Content -Path $p -Value '{ "fenced_dirs": ["D:/Clients"], "fenced_drives": ["Q:"] }' -Encoding ASCII
        $c = Read-RedactionConfig $p
        @($c.fenced_dirs) | Should -Be @('D:/Clients')
        @($c.fenced_drives) | Should -Be @('Q:')
    }
}

Describe 'Section: redacts before writing, and indexes the file' {
    It 'writes the redacted section text and one _index line' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules -RedactDirs 'D:/Clients'
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '99_test' { 'path C:\Users\jdoe\x on JDOE-DESKTOP'; 'D:\Clients\big.iso' }
        $written = Get-Content (Join-Path $TestDrive '99_test.txt') -Raw
        $written | Should -Not -Match '(?i)jdoe'
        $written | Should -Not -Match '(?i)clients'
        $written | Should -Match ([regex]::Escape('%USERPROFILE%\x on [HOST]'))
        $script:index | Should -HaveCount 1
        $script:index[0] | Should -Match '^99_test\s+\d+ lines\s+\d+ ms$'
    }

    It 'skips a section not named in -Sections' {
        $OutDir = $TestDrive
        $Sections = @('00_system')
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '98_skipped' { 'x' }
        Test-Path (Join-Path $TestDrive '98_skipped.txt') | Should -BeFalse
    }
}

Describe 'Trunc' {
    It 'collapses whitespace and cuts with an ellipsis' {
        Trunc "a   b`r`n c" 10 | Should -Be 'a b c'
        Trunc 'abcdefghij' 4 | Should -Be 'abcd...'
        Trunc '' 4 | Should -Be ''
    }
}
