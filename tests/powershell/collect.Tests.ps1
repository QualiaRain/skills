# Pester 5 tests for skills/pc-health-sweep/scripts/collect.ps1: the redaction layer, the config
# fail-closed path, and Section's redact-before-write. The script is dot-sourced, which stops at its
# guard with only the functions defined. Two blocks run the script itself, which only reads: 'started with
# -File' (two sections) and 'a full sweep of this machine' (all of them, about 45 seconds). All names below
# are made up.

BeforeAll {
    $script:collect = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\pc-health-sweep\scripts\collect.ps1')).Path
    . $script:collect
    function New-TestRules {
        param($Config, [string[]]$RedactDirs, [string]$UserName = 'jdoe', [string]$ComputerName = 'JDOE-DESKTOP', [string]$UserDomain = 'CORP')
        New-RedactionRules -Config $Config -RedactDirs $RedactDirs -HomeDir "C:\Users\$UserName" -UserProfile "C:\Users\$UserName" `
            -UserName $UserName -ComputerName $ComputerName -UserDomain $UserDomain
    }
    # As on a system set to that language and region.
    function Invoke-InCulture([string]$Name, [scriptblock]$Script) {
        $thread = [Threading.Thread]::CurrentThread
        $before = $thread.CurrentCulture
        $thread.CurrentCulture = $Name
        try { & $Script } finally { $thread.CurrentCulture = $before }
    }
}

Describe 'collect.ps1 dot-source guard' {
    It 'defines the redaction functions without running the sweep' {
        Get-Command Redact, New-RedactionRules, Read-RedactionConfig, Section, Trunc -CommandType Function | Should -HaveCount 5
    }

    It 'stops at the guard: nothing from the main body has run' {
        # The main body sets both right after the guard.
        Get-Variable -Name redaction, since7 -ErrorAction SilentlyContinue | Should -BeNullOrEmpty
    }
}

Describe 'Expand-ListArg (pwsh -File passes a,b as one string)' {
    It 'splits a section list that arrived as one string, and leaves a real array alone' {
        Expand-ListArg '05_events_hardware_stability,09_gpu' | Should -Be @('05_events_hardware_stability', '09_gpu')
        Expand-ListArg '05_events_hardware_stability', '09_gpu' | Should -Be @('05_events_hardware_stability', '09_gpu')
        Expand-ListArg '09_gpu' | Should -Be '09_gpu'
        Expand-ListArg $null | Should -BeNullOrEmpty
    }

    It 'splits folders that arrived as one string, with or without their quotes' {
        $want = @('D:/Private', 'C:/Users/me/Documents/Taxes')
        Expand-ListArg 'D:/Private,C:/Users/me/Documents/Taxes' -Paths | Should -Be $want
        Expand-ListArg "'D:/Private','C:/Users/me/Documents/Taxes'" -Paths | Should -Be $want
        Expand-ListArg 'D:/Private', 'C:/Users/me/Documents/Taxes' -Paths | Should -Be $want
        Expand-ListArg '~/Private,\\srv\share' -Paths | Should -Be @('~/Private', '\\srv\share')
    }

    It 'splits in front of a variable too: <Second>' -ForEach @(
        @{ Second = '%OneDrive%/Taxes' }, @{ Second = '%7ZIP_HOME%/x' }, @{ Second = '%CD%/x' },  # the last two begin almost like %7A and %CD%8A
        @{ Second = '$env:OneDrive/Taxes' }  # is refused later, which needs the split
    ) {
        Expand-ListArg "D:/Private,$Second" -Paths | Should -Be @('D:/Private', $Second)
        Expand-ListArg "'D:/Private', '$Second'" -Paths | Should -Be @('D:/Private', $Second)
    }

    It 'keeps a folder whose name contains a comma as one folder' {
        foreach ($name in 'D:/Clients/Smith, Jones and Co', 'D:/Clients/Smith, 50% Co', 'D:/M%C3%BCller,%20S%C3%B6hne', 'D:/Smith,%C3%96zil') {
            Expand-ListArg $name -Paths | Should -Be $name
        }
    }
}

Describe 'collect.ps1 started with -File, as SKILL.md starts it' {
    BeforeAll {
        function Invoke-Collect([string[]]$Arguments) {
            # 5.1 turns redirected stderr of a native command into errors; they must not stop the test.
            $ErrorActionPreference = 'Continue'
            $exe = (Get-Process -Id $PID).Path
            # A config path that does not exist: the run must not read the real one of this account.
            $text = & $exe -NoProfile -ExecutionPolicy Bypass -File $script:collect -RedactConfig (Join-Path $TestDrive 'none.json') @Arguments 2>&1 | Out-String -Width 500
            @{ Text = $text; ExitCode = $LASTEXITCODE }
        }
    }

    It 'runs every section of a comma list and fences every folder of a comma list' {
        $dir = Join-Path $TestDrive 'run [1]'
        $r = Invoke-Collect '-OutDir', $dir, '-Sections', '06_crash_dumps_wer,15_installed_apps_recent', '-RedactDirs', 'C:/Windows/Minidump,C:/ProgramData/Microsoft'
        $r.ExitCode | Should -Be 0
        $r.Text | Should -Match 'COLLECTION COMPLETE'
        $r.Text | Should -Match ([regex]::Escape('+ 2 folder(s)'))
        @(Get-ChildItem -LiteralPath $dir).Count | Should -Be 3
        foreach ($f in '06_crash_dumps_wer.txt', '15_installed_apps_recent.txt', '_index.txt') { Test-Path -LiteralPath (Join-Path $dir $f) | Should -BeTrue -Because $f }
        $written = Get-Content -LiteralPath (Join-Path $dir '06_crash_dumps_wer.txt') -Raw
        $written | Should -Match ([regex]::Escape('[FENCED]'))
        $written | Should -Not -Match ([regex]::Escape('C:\Windows\Minidump'))
        $written | Should -Not -Match ([regex]::Escape('C:\ProgramData\Microsoft'))
    }

    It 'stops at a stray word, such as the second half of a folder name that was not quoted' {
        $stray = Join-Path $TestDrive 'stray'  # the sweep must not take it for -OutDir, or for a config path that does not exist
        $r = Invoke-Collect '-Sections', '06_crash_dumps_wer', '-RedactDirs', 'D:/My', $stray
        $r.ExitCode | Should -Not -Be 0
        $r.Text | Should -Not -Match 'COLLECTION COMPLETE'
        Test-Path -LiteralPath $stray | Should -BeFalse
    }

    It 'refuses an unknown section instead of completing an empty sweep' {
        $r = Invoke-Collect '-OutDir', (Join-Path $TestDrive 'unknown'), '-Sections', '06_crash_dumps_wer,nope_section'
        $r.ExitCode | Should -Not -Be 0
        $r.Text | Should -Match 'Unknown section'
        $r.Text | Should -Not -Match 'COLLECTION COMPLETE'
    }
}

Describe 'collect.ps1: a full sweep of this machine' {
    It 'finishes every section, and no file holds the user name, the host name or a fenced folder' {
        $dir = Join-Path $TestDrive 'full'
        $ErrorActionPreference = 'Continue'
        $text = & (Get-Process -Id $PID).Path -NoProfile -ExecutionPolicy Bypass -File $script:collect -OutDir $dir -RedactDirs 'C:/Program Files' `
            -RedactConfig (Join-Path $TestDrive 'none.json') 2>&1 | Out-String -Width 500
        $LASTEXITCODE | Should -Be 0 -Because $text
        $index = @(Get-Content -LiteralPath (Join-Path $dir '_index.txt'))
        Write-Host ($index -join "`n")  # what each section costs, for the CI log
        $index.Count | Should -Be $sectionNames.Count
        # No section stopped, and no command in one failed outright.
        Select-String -Path (Join-Path $dir '*.txt') -Pattern '^ERROR: |SECTION ERROR' | ForEach-Object { $_.Line } | Should -BeNullOrEmpty
        $read = @{}
        foreach ($s in '00_system', '02_events_system_errors', '08_memory_cpu_power') { $read[$s] = Get-Content -LiteralPath (Join-Path $dir "$s.txt") -Raw }
        foreach ($d in 'InstallDate', 'LastBoot') { $read['00_system'] | Should -Match "$d\: \d{4}-\d\d-\d\d \d\d:" -Because '01/02/2027 is two days' }
        $read['02_events_system_errors'] | Should -Match 'System log oldest record: \d{4}-\d\d-\d\d \d\d:'
        $read['08_memory_cpu_power'] | Should -Match '(?i)\\processor\(_total\)\\% processor time +\d'
        $read['08_memory_cpu_power'] | Should -Not -Match 'not read: \\(Processor|System|Memory)'
        $private = @($env:USERNAME, $env:COMPUTERNAME, 'C:\Program Files' | ForEach-Object { [regex]::Escape($_) }) + 'C:\\PROGRA~1', 'C:\\Users\\[^\\\r\n]*~\d'
        foreach ($f in Get-ChildItem -LiteralPath $dir) {
            $t = Get-Content -LiteralPath $f.FullName -Raw
            foreach ($p in $private) { $t | Should -Not -Match $p -Because $f.Name }
        }
    }
}

Describe 'collect.ps1 section bodies (parsed, not run)' {
    BeforeAll {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:collect, [ref]$null, [ref]$null)
        $commands = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true))
    }

    It 'lists exactly the sections it has' {
        $called = @($commands | Where-Object { $_.GetCommandName() -eq 'Section' } | ForEach-Object { $_.CommandElements[1].Value })
        $called.Count | Should -BeGreaterThan 0
        $called | Should -Be $sectionNames
    }

    It 'uses only parameters that the built-in cmdlets have in this PowerShell version' {
        $checked = 0
        $bad = foreach ($c in $commands) {
            $name = $c.GetCommandName()
            if (-not $name) { continue }
            $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
            # Only the cmdlets that ship with PowerShell: their parameters are what differs between 5.1 and 7.
            if (-not $cmd -or $cmd.CommandType -ne 'Cmdlet' -or $cmd.Source -notlike 'Microsoft.PowerShell.*') { continue }
            $known = @($cmd.Parameters.Values | ForEach-Object { $_.Name; $_.Aliases })
            foreach ($p in $c.CommandElements) {
                if ($p -isnot [System.Management.Automation.Language.CommandParameterAst]) { continue }
                $checked++
                if (-not ($known -like ($p.ParameterName + '*'))) { "$name -$($p.ParameterName), line $($p.Extent.StartLineNumber)" }
            }
        }
        $checked | Should -BeGreaterThan 50
        $bad | Should -BeNullOrEmpty
    }

    It 'leaves the width of its tables to Section, which redacts before anything is cut' {
        @($commands | Where-Object { $_.GetCommandName() -eq 'Out-String' }).Count | Should -Be 1
    }

    It 'passes each nvidia-smi list as one argument' {
        # 'a, b' (with the space) reaches a native command as two arguments; 'a,b' as one.
        $smi = @($commands | Where-Object { $_.GetCommandName() -eq 'nvidia-smi' })
        $smi.Count | Should -BeGreaterThan 0
        @($smi | ForEach-Object { $_.CommandElements } | Where-Object { $_ -is [System.Management.Automation.Language.ArrayLiteralAst] -and $_.Extent.Text -match ',\s' }) | Should -BeNullOrEmpty
    }

    It 'passes both process lists of nvidia-smi through Hide-CutPath' {
        $lists = @($commands | Where-Object { $_.GetCommandName() -eq 'nvidia-smi' -and ($_.CommandElements.Count -eq 1 -or $_.Extent.Text -match 'compute-apps') })
        $lists.Count | Should -Be 2
        foreach ($l in $lists) { $l.Parent.Extent.Text | Should -Match 'Hide-CutPath' }
    }

    It 'leaves the rows of a fenced folder or drive out of <Command>, because their other columns can name it' -ForEach @(
        @{ Command = 'Get-SmbShare'; Kept = 'Music', 'IPC$'; Gone = 'Taxes|returns|X\$'; Rows = @(
                @{ Name = 'Taxes'; Path = 'D:\Taxes'; Description = 'returns' }, @{ Name = 'X$'; Path = 'X:\'; Description = 'Default share' }
                @{ Name = 'Music'; Path = 'D:\Music'; Description = '' }, @{ Name = 'IPC$'; Path = ''; Description = 'Remote IPC' }) }
        @{ Command = 'Get-SmbMapping'; Kept = 'M:', '\\nas\music'; Gone = 'X:|divorce'; Rows = @(
                @{ LocalPath = 'X:'; RemotePath = '\\nas\divorce'; Status = 'OK' }, @{ LocalPath = 'M:'; RemotePath = '\\nas\music'; Status = 'OK' }) }
    ) {
        function Get-SmbShare { [CmdletBinding()] param() $Rows | ForEach-Object { [pscustomobject]$_ } }
        function Get-SmbMapping { [CmdletBinding()] param() $Rows | ForEach-Object { [pscustomobject]$_ } }
        # The script's own line, run with those.
        $line = @($commands | Where-Object { $_.GetCommandName() -eq $Command })
        $line.Count | Should -Be 1
        $redaction = New-TestRules -RedactDirs 'D:/Taxes' -Config ([pscustomobject]@{ fenced_drives = @('X:') })
        $out = & ([scriptblock]::Create($line[0].Parent.Extent.Text)) | Out-String -Width 500
        foreach ($k in $Kept) { $out | Should -Match ([regex]::Escape($k)) }
        $out | Should -Not -Match $Gone
    }
}

# Each test runs the script's own line with a stand-in for the command, which answers as Windows does in another language.
Describe 'collect.ps1 on a Windows that is not in English' {
    BeforeAll {
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($script:collect, [ref]$null, [ref]$null)
        $commands = @($ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true))
        function Get-OwnLine([string]$Command, [string]$With, [int]$Count = 1) {
            $found = @($commands | Where-Object { $_.GetCommandName() -eq $Command -and $_.Parent.Extent.Text.Contains($With) })
            $found.Count | Should -Be $Count -Because "$Command ... $With"
            $found | ForEach-Object { [scriptblock]::Create($_.Parent.Extent.Text) }
        }
    }

    It 'asks for the performance counters by their names in the language of the system' {
        # Only the list of the other language is made up. The one in English is the one of this machine.
        $real = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Perflib\CurrentLanguage').Counter
        $real[[array]::IndexOf($real, '238') + 1] | Should -Be 'Processor'
        function Get-ItemProperty {
            [CmdletBinding()] param($Path)
            if ($Path -like '*CurrentLanguage') { [pscustomobject]@{ Counter = '1', '1847', '4', 'Speicher', '6', 'Prozessorzeit (%)', '238', 'Prozessor' } }
            else { Microsoft.PowerShell.Management\Get-ItemProperty $Path }
        }
        Get-LocalCounterPath '\Processor(_Total)\% Processor Time', '\Memory\No Such Counter', '\No Such Object(*)\% Processor Time' |
            Should -Be @('\Prozessor(_Total)\Prozessorzeit (%)', '\Speicher\No Such Counter', '\No Such Object(*)\Prozessorzeit (%)')
    }

    It 'names each performance counter that gave nothing' {
        $ctr = '\Prozessor(_Total)\Prozessorzeit (%)', '\Netzwerkschnittstelle(*)\Gesamtanzahl Bytes/s', '\Speicher\Seiten/s'
        $s = [pscustomobject]@{ CounterSamples = '\\pc\prozessor(_total)\prozessorzeit (%)', '\\pc\netzwerkschnittstelle(intel[r] i225)\gesamtanzahl bytes/s' | ForEach-Object { [pscustomobject]@{ Path = $_ } } }
        $line = Get-OwnLine 'Where-Object' 'not read: '
        & $line | Should -Be '  not read: \Speicher\Seiten/s'
        $s = $null  # not one counter was found
        @(& $line).Count | Should -Be 3
    }

    It 'shows the limits of the processor: the last two lines are the current ones' {
        function powercfg {
            'GUID des Energieschemas: 381b4222-f694-41f0-9685-ff5bb260df2e  (Ausbalanciert)', '      Maximalwert: 0x00000064', '      Inkrement: 0x00000001'
            '    Index der aktuellen Wechselstromeinstellung: 0x00000005', '    Index der aktuellen Gleichstromeinstellung: 0x00000007', ''
        }
        foreach ($l in Get-OwnLine 'powercfg' '/q ' -Count 2) {
            (& $l | Out-String).Trim() | Should -Match '^Index der aktuellen Wechselstromeinstellung: 0x00000005\s+Index der aktuellen Gleichstromeinstellung: 0x00000007$'
        }
    }

    It 'lists the members of the built-in groups, whose names Windows translates' {
        function Get-LocalGroupMember {
            [CmdletBinding()] param([Parameter(Position = 0)][string]$Group, [string]$SID)
            $name = @{ 'S-1-5-32-544' = 'PC\Anna'; 'S-1-5-32-555' = 'PC\Ben' }["$SID"]
            if ($name) { [pscustomobject]@{ Name = $name; PrincipalSource = 'Local'; ObjectClass = 'Benutzer' } } else { Write-Error "Die Gruppe $Group wurde nicht gefunden." }
        }
        $admins, $remote = Get-OwnLine 'Get-LocalGroupMember' '' -Count 2 | ForEach-Object { & $_ | Out-String }
        $admins | Should -Match 'PC\\Anna'
        $remote | Should -Match 'PC\\Ben'
    }

    It 'counts crashed programs by their name, which may have a blank' {
        function Get-WinEvent {
            [CmdletBinding()] param([hashtable]$FilterHashtable)
            $events = @(1000, 'My App.exe', '1.0') * 4 + @(1002, 'explorer.exe', '10.0') * 3
            $events += 1005, 'D:\a font.ttf', 'Acrobat Distiller'                # the file that could not be read, then the program
            $events += 1000, '', '1.0', 1003, 'D:\x', 'y'
            for ($i = 0; $i -lt $events.Count; $i += 3) {
                [pscustomobject]@{ Id = $events[$i]; Message = "Name der fehlerhaften Anwendung: $($events[$i + 1]), Version: 1.0"; Properties = @($events[$i + 1], $events[$i + 2] | ForEach-Object { [pscustomobject]@{ Value = $_ } }) }
            }
        }
        @(& (Get-OwnLine 'Get-WinEvent' "'Application Hang'; StartTime = `$since30") | ForEach-Object { $_.Trim() }) |
            Should -Be @('4  My App.exe', '3  explorer.exe', '2  unknown', '1  Acrobat Distiller')
    }

    It 'does not report a query that found no events as an error' {
        $q = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Q' }, $true)
        . ([scriptblock]::Create($q.Extent.Text))
        $script:qerrs = New-Object System.Collections.Generic.List[string]
        Q @{ LogName = 'System'; StartTime = (Get-Date).AddDays(1) } | Should -BeNullOrEmpty  # the real command: nothing is from tomorrow
        $script:qerrs | Should -BeNullOrEmpty
        function Get-WinEvent {
            [CmdletBinding()] param([hashtable]$FilterHashtable)
            $text = if ($FilterHashtable.Id -eq 1) { 'Es wurden keine Ereignisse gefunden, die den angegebenen Auswahlkriterien entsprechen.', 'NoMatchingEventsFound' } else { 'Falscher Parameter.', 'System.Diagnostics.Eventing.Reader.EventLogException' }
            $PSCmdlet.ThrowTerminatingError((New-Object System.Management.Automation.ErrorRecord (New-Object Exception $text[0]), $text[1], 'ObjectNotFound', $null))
        }
        Q @{ LogName = 'System'; Id = 1 } | Should -BeNullOrEmpty
        $script:qerrs | Should -BeNullOrEmpty
        Q @{ LogName = 'System'; Id = 2 } | Should -BeNullOrEmpty
        $script:qerrs | Should -Match 'Falscher Parameter'
    }

    It 'finds the power settings of a network adapter by their keyword' {
        function Get-NetAdapter { [CmdletBinding()] param([switch]$Physical) [pscustomobject]@{ Name = 'Ethernet'; Status = 'Up' } }
        function Get-NetAdapterAdvancedProperty {
            [CmdletBinding()] param($Name)
            [pscustomobject]@{ DisplayName = 'Energieeffizientes Ethernet'; RegistryKeyword = '*EEE'; DisplayValue = 'Ein' }
            [pscustomobject]@{ DisplayName = 'Netzwerkadresse'; RegistryKeyword = 'NetworkAddress'; DisplayValue = '--' }
        }
        & (Get-OwnLine 'Get-NetAdapter' '-Physical') | Should -Be '  Ethernet: Energieeffizientes Ethernet = Ein'
    }

    It 'knows the Windows folder in capitals on a Turkish system' {
        function Get-CimInstance {
            [CmdletBinding()] param($ClassName)
            foreach ($state in 'Running', 'Stopped') {
                foreach ($p in 'C:\WINDOWS\system32\svchost.exe -k netsvcs', 'C:\Windows\servicing\x.exe', 'D:\Tools\mine.exe') { [pscustomobject]@{ Name = 'svc'; State = $state; StartMode = 'Auto'; PathName = $p } }
            }
        }
        $rows = 'C:\WINDOWS\Explorer.EXE', 'C:\Program Files\x\y.exe', 'D:\Tools\mine.exe' | ForEach-Object { [pscustomobject]@{ Name = $_; Company = ''; Path = $_ } }
        $lines = @(Get-OwnLine 'Get-CimInstance' 'servicing' -Count 2) + (Get-OwnLine 'Sort-Object' 'x86')
        foreach ($l in $lines) {
            $out = Invoke-InCulture 'tr-TR' { & $l | Out-String -Width 300 }
            $out | Should -Match 'mine\.exe'
            $out | Should -Not -Match '(?i)svchost|servicing|explorer|y\.exe'
        }
    }

    It 'knows the makers of system software on a Turkish system' {
        $apps = 'NVIDIA App', 'Intel(R) Chipset Device Software', 'MSI Center', 'GIGABYTE Control Center', 'Text Editor' | ForEach-Object { [pscustomobject]@{ DisplayName = $_; DisplayVersion = '1'; Publisher = 'x' } }
        $out = Invoke-InCulture 'tr-TR' { & (Get-OwnLine 'Where-Object' 'antivirus') | Out-String -Width 300 }
        foreach ($n in 'NVIDIA App', 'Intel\(R\)', 'MSI Center', 'GIGABYTE') { $out | Should -Match $n }
        $out | Should -Not -Match 'Text Editor'
    }

    It 'gets the texts of events where the region is not the language of the system, such as English Windows in Germany' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        $texts = foreach ($c in (Get-UICulture).Name, 'de-DE', 'tr-TR', 'ja-JP') {
            Invoke-InCulture $c { Section "94_texts_$c" { @(Get-WinEvent -LogName System -MaxEvents 300 -Oldest | Where-Object { $_.Message }).Count } }
            (Get-Content (Join-Path $TestDrive "94_texts_$c.txt") -Raw).Trim()
        }
        [int]$texts[0] | Should -BeGreaterThan 100
        $texts | Should -Be @(, $texts[0] * 4)
    }

    It 'lists the apps of the last 45 days where years are counted differently: <Culture>' -ForEach @(@{ Culture = 'th-TH' }, @{ Culture = 'ar-SA' }) {
        $recent = (Get-Date).AddDays(-1).ToString('yyyyMMdd', [Globalization.CultureInfo]::InvariantCulture)
        function Get-ItemProperty {
            [CmdletBinding()] param($Path)
            foreach ($a in @('new', $recent), @('old', '20200102')) { [pscustomobject]@{ DisplayName = "$($a[0]) app"; DisplayVersion = '1'; Publisher = 'x'; InstallDate = $a[1] } }
        }
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        $call = @($commands | Where-Object { $_.GetCommandName() -eq 'Section' -and $_.CommandElements[1].Value -eq '15_installed_apps_recent' })
        Invoke-InCulture $Culture { & ([scriptblock]::Create($call[0].Extent.Text)) }
        $written = Get-Content (Join-Path $TestDrive '15_installed_apps_recent.txt') -Raw
        $written | Should -Match 'new app'
        $written | Should -Not -Match 'old app'
    }
}

Describe 'Hide-CutPath' {
    It 'keeps only the file name of a program, because its folder may no longer be recognised: <Line>' -ForEach @(
        @{ Line = '|    0   N/A  N/A           14284    C+G   ...vate\Acme plan\render.exe          N/A      |'
            Want = '|    0   N/A  N/A           14284    C+G   ...\render.exe          N/A      |' }
        @{ Line = "14284, D:\M$([char]0xB3)ller\Acme plan\render.exe, 310 MiB"; Want = '14284, ...\render.exe, 310 MiB' }  # the accented letter arrived as another one
        @{ Line = '|  C+G   C:\Windows\explorer.exe   N/A |'; Want = '|  C+G   ...\explorer.exe   N/A |' }
        @{ Line = 'I:\x\y.exe'; Want = '...\y.exe' }
        @{ Line = '|  C+G   \\nas\Acme plan\render.exe   N/A |'; Want = '|  C+G   ...\render.exe   N/A |' }
    ) {
        Invoke-InCulture 'tr-TR' { Hide-CutPath $Line } | Should -Be $Want
    }

    It 'leaves other lines alone' {
        foreach ($l in '|   0  NVIDIA GeForce RTX 4090 ...  WDDM  |', 'pid, process_name, used_gpu_memory [MiB]', '14284, [N/A], [N/A]', '') { Hide-CutPath $l | Should -Be $l }
    }
}

Describe 'Get-RegistryValues' {
    It 'leaves out only what the registry provider adds' {
        $key = [pscustomobject]@{ PSUAMain = 'a'; pservice = 'b'; OneDrive = 'c'; PSPath = 'x'; PSParentPath = 'x'; PSChildName = 'x'; PSDrive = 'x'; PSProvider = 'x' }
        @(Get-RegistryValues $key | ForEach-Object { $_.Name }) | Should -Be @('PSUAMain', 'pservice', 'OneDrive')
    }

    It 'returns nothing for a key that does not exist' {
        Get-RegistryValues $null | Should -BeNullOrEmpty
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

    It 'replaces a name behind an encoded character, such as %5C for a backslash' {
        $text = 'viewer?file=E%3A%5COld%5Cjdoe%5CMy%20jdoe.jpg&share=%2F%2Fjdoe-desktop%2Fx'
        Redact $text $rules | Should -Be 'viewer?file=E%3A%5COld%5C[USER]%5CMy%20[USER].jpg&share=%2F%2F[HOST]%2Fx'
    }

    It 'replaces a name with a space or an accented letter as links write it: <User> in <Line>' -ForEach @(
        @{ User = 'John Doe'; Line = '/mnt/e/John%20Doe/x ?f=E%3A%5COld%5CJohn%20Doe%5Cx ?q=john+doe'; Want = '/mnt/e/[USER]/x ?f=E%3A%5COld%5C[USER]%5Cx ?q=[USER]' }
        @{ User = "Jos$([char]0xE9) Ruiz"; Line = '/mnt/e/Jos%C3%A9%20Ruiz/x jos%c3%a9+ruiz'; Want = '/mnt/e/[USER]/x [USER]' }
        @{ User = "Jos$([char]0xE9)"; Line = 'file:///C:/Users/Jos%C3%A9/x file:///c%3A/Users/Jos%C3%A9/y'; Want = 'file:///%USERPROFILE%/x file:///%USERPROFILE%/y' }
        @{ User = 'John Doe'; Line = 'C%3A%5CUsers%5CJohn%20Doe%5Cx'; Want = '%USERPROFILE%%5Cx' }
        @{ User = 'John Doe'; Line = '/mnt/e/John%20Doering/x John%2FDoe JohnDoe'; Want = '/mnt/e/John%20Doering/x John%2FDoe JohnDoe' }
        @{ User = "Jos$([char]0xE9)"; Line = '/mnt/e/Jos%C3%A8/x Jose'; Want = '/mnt/e/Jos%C3%A8/x Jose' }
    ) {
        Redact $Line (New-TestRules -UserName $User) | Should -Be $Want
    }

    It 'leaves a name inside a longer word alone' {
        Redact 'jdoesmith and corporate, 5Cjdoe' $rules | Should -Be 'jdoesmith and corporate, 5Cjdoe'
        # An accented letter is a letter too. Japanese has no spaces between words, so there the name must go.
        $r = New-TestRules -UserName 'Ben'
        foreach ($t in "das wird ben$([char]0xF6)tigt", "C:\Users\Ben$([char]0xF6)\x") { Redact $t $r | Should -Be $t }
        Redact "$([char]0x30E6)Ben$([char]0x306F) (BEN)" $r | Should -Be "$([char]0x30E6)[USER]$([char]0x306F) ([USER])"
    }

    It 'finds a name next to a quote, dash or no-break space that was read in code page <Page>' -ForEach @(
        foreach ($page in 1252, 1250, 1254, 1257, 850, 437, 852, 857) { @{ Page = $page } }
    ) {
        # Windows itself shows the hotspot of an iPhone so: the curly apostrophe of "John's iPhone" is UTF-8, read as ANSI.
        if ($PSVersionTable.PSVersion.Major -gt 5) { [Text.Encoding]::RegisterProvider([Text.CodePagesEncodingProvider]::Instance) }
        $encoding = [Text.Encoding]::GetEncoding($Page)
        $r = New-TestRules -UserName 'john'
        $pairs = @(0x2018, 0x2019), @(0x201C, 0x201D), @(0x201E, 0x201C), @(0x2013, 0x2014), @(0xA0, 0xA0), @(0xAB, 0xBB)
        foreach ($line in @("john$([char]0x2019)s iPhone") + @($pairs | ForEach-Object { "$([char]$_[0])john$([char]$_[1])" })) {
            $garbled = $encoding.GetString([Text.Encoding]::UTF8.GetBytes($line))
            Redact $garbled $r | Should -Be $garbled.Replace('john', '[USER]')
        }
    }

    It 'hides a password or token that a name gives away, and the account in a URL: <Line>' -ForEach @(
        @{ Line = '"C:\Program Files\agent\agent.exe" run --token zqSecret.a-b_c= --log info'; Want = '"C:\Program Files\agent\agent.exe" run --token [SECRET] --log info' }
        @{ Line = 'x.exe --client-secret="zq secret" /pass:zqSecret -pw zqSecret -Password ''zq secret'' end'; Want = 'x.exe --client-secret=[SECRET] /pass:[SECRET] -pw [SECRET] -Password [SECRET] end' }
        @{ Line = '"x.exe --api_key zqSecret"  CORP\jdoe'; Want = '"x.exe --api_key [SECRET]"  [DOMAIN]\[USER]' }
        @{ Line = 'curl https://bob:zq@Secret@web:8443/a?access_token=zqSecret -H "Authorization: Bearer zqSecret"'; Want = 'curl https://[SECRET]@web:8443/a?access_token=[SECRET] -H "Authorization: Bearer [SECRET]"' }
        @{ Line = 'x "Server=db;Pwd=zqSecret" /p:DbPassword=zqSecret AccountKey=zqSecret=='; Want = 'x "Server=db;Pwd=[SECRET]" /p:DbPassword=[SECRET] AccountKey=[SECRET]' }
        @{ Line = "x --token `"zq secret`r`nnext line"; Want = "x --token [SECRET]`r`nnext line" }
        @{ Line = 'x -Command "y -Password (ConvertTo-SecureString ''zq Secret'' -AsPlainText -Force) -B"'; Want = 'x -Command "y -Password [SECRET] -B"' }
        @{ Line = 'x -Password (ConvertTo-SecureString ("zq" + "Secret") -AsPlainText -Force) -B'; Want = 'x -Password [SECRET] -B' }
        @{ Line = 'x --password (ab)zqSecret -B --auth.token zqSecret'; Want = 'x --password [SECRET] -B --auth.token [SECRET]' }
    ) {
        Redact $Line $rules | Should -Be $Want
        Redact $Want $rules | Should -Be $Want -Because 'a cell passes through here twice: in Trunc and with its section'
    }

    It 'leaves alone what only looks like one: <_>' -ForEach @(
        'chrome.exe --password-store=basic --token-file C:\x\token.txt --max-tokens 4096 --bypass y'
        'X, Version=1.0.0.0, Culture=neutral, PublicKeyToken=31bf3856ad364e35'
        'powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:\x\y.ps1'
        'TokenBroker  Running    PasswordLastSet PasswordRequired    Password: none'
        'C:\tools\token x, /mnt/d/secret y, http://web:8080/a@b, ssh.exe me@web'
        '1Password = "C:\x\1Password.exe" --silent'
    ) { Redact $_ $rules | Should -Be $_ }

    It 'is not held up by one long word' {
        $time = [Diagnostics.Stopwatch]::StartNew()
        foreach ($t in ('token' * 8000), ('-' * 40000), (' --token' * 5000)) { $null = Redact $t $rules }
        $time.Elapsed.TotalSeconds | Should -BeLessThan 5
    }

    It 'does not redact a 2-letter user name as a bare word, but still redacts the profile path' {
        $r = New-TestRules -UserName 'al' -ComputerName 'BOX1' -UserDomain 'BOX1'
        $out = Redact 'also all; al; C:\Users\al\Desktop' $r
        $out | Should -Be 'also all; al; %USERPROFILE%\Desktop'
        Redact 'C:\Users\alice\x.exe' $r | Should -Be 'C:\Users\alice\x.exe'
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
        # Unquoted, nothing marks where the path ends: the rest of the line goes too.
        $out | Should -Be 'open [FENCED]'
    }

    It 'leaves nothing of a path with spaces or an apostrophe in it' {
        $r = New-TestRules -RedactDirs 'D:/Clients' -Config ([pscustomobject]@{ fenced_drives = @('X:') })
        Redact 'run "D:\Clients\Acme Holdings\Q3 plan.xlsx" -q' $r | Should -Be 'run "[FENCED]" -q'
        Redact 'D:\Clients\Acme Holdings\tools\sync agent.exe   Running' $r | Should -Be '[FENCED]   Running'
        Redact "D:\Clients\O'Neil\invoice.pdf" $r | Should -Be '[FENCED]'
        Redact '"X:\Tax Returns 2025\summary.pdf" ok' $r | Should -Be '"[FENCED]" ok'
        # How Defender names a file inside an archive.
        Redact 'file:_D:\Clients\mail.zip->Acme plan\viewer.exe' $r | Should -Be 'file:_[FENCED]'
        Redact '<Path>D:\Clients\a-b</Path>' $r | Should -Be '<Path>[FENCED]</Path>'
    }

    It 'also replaces a folder written with the 8.3 names that Windows gives long names' {
        $dir = (New-Item -ItemType Directory -Path (Join-Path $TestDrive 'Tax Returns 2025\old letters')).FullName
        $fso = New-Object -ComObject Scripting.FileSystemObject
        $parent, $leaf = (Split-Path $dir | ForEach-Object { $fso.GetFolder($_).ShortPath }), $fso.GetFolder($dir).ShortName
        "$parent\$leaf" | Should -Match '~\d\\\S+~\d$' -Because 'the test needs a volume with 8.3 names'
        foreach ($fence in $dir, "$parent\$leaf") {
            $r = New-TestRules -RedactDirs $fence
            foreach ($p in "$parent\$leaf", "$parent\old letters", (Join-Path (Split-Path $dir) $leaf), $dir) {
                Redact "$p\bank statement.pdf" $r | Should -Be '[FENCED]' -Because "$fence is fenced and $p is that folder"
            }
            Redact "$parent\other.pdf" $r | Should -Be "$parent\other.pdf"
            Redact "`"/mnt/c/x/$leaf/bank statement.pdf`"" $r | Should -Be '"/mnt/c/x/[FENCED-NAME]"'
            $env:TEST_SHORT = "$parent\$leaf"  # as TEMP often is
            try { Redact '"%TEST_SHORT%\bank statement.pdf"' (New-TestRules -RedactDirs $fence) | Should -Be '"[FENCED]"' }
            finally { Remove-Item Env:TEST_SHORT }
        }
    }

    It 'cuts any other path at a folder with the name of a fenced one: <Line>' -ForEach @(
        @{ Line = 'The name of the file is "\Clients\Acme\plan.docx".'; Want = 'The name of the file is "\[FENCED-NAME]".' }      # NTFS events
        @{ Line = '[PROCESS] \Device\HarddiskVolume5\Clients\Acme\a b.exe'; Want = '[PROCESS] \Device\HarddiskVolume5\[FENCED-NAME]' } # powercfg /requests
        @{ Line = '\\?\Volume{1b2c-3d}\Clients\Acme\x.db'; Want = '\\?\Volume{1b2c-3d}\[FENCED-NAME]' }
        @{ Line = 'wsl.exe -e "/mnt/d/Clients/Acme/run.sh" -v'; Want = 'wsl.exe -e "/mnt/d/[FENCED-NAME]" -v' }
        @{ Line = '"\\nas\d$\Clients\Acme\x.pdf"'; Want = '"\\nas\d$\[FENCED-NAME]"' }
        @{ Line = '"%HOMEDRIVE%%HOMEPATH%\Clients\Acme\sync.vbs"'; Want = '"%HOMEDRIVE%%HOMEPATH%\[FENCED-NAME]"' }
        @{ Line = '& "C:\Users\$env:USERNAME\Clients\Acme\sync.ps1"'; Want = '& "C:\Users\$env:USERNAME\[FENCED-NAME]"' }
        @{ Line = 'E:\Backup\Clients\Acme plan.pdf   12 KB'; Want = 'E:\Backup\[FENCED-NAME]   12 KB' }
        @{ Line = 'docker run -v /mnt/d/Clients:/data img'; Want = 'docker run -v /mnt/d/[FENCED-NAME]:/data img' }
        @{ Line = 'E:\old\Clients;C:\lib (E:\old\Clients), E:\old\Clients.'; Want = 'E:\old\[FENCED-NAME];C:\lib (E:\old\[FENCED-NAME]), E:\old\[FENCED-NAME].' }
        @{ Line = 'file:_E:\Backup\Clients.zip->Clients/2025/x.exe'; Want = 'file:_E:\Backup\Clients.zip->[FENCED-NAME]' }   # Defender, a file in an archive
        @{ Line = '"/mnt/e/Backup 2024/Clients/x.pdf" file:_E:\b.zip->2024/Clients/y.exe'; Want = '"/mnt/e/Backup 2024/[FENCED-NAME]" file:_E:\b.zip->2024/[FENCED-NAME]' }
        @{ Line = 'E:\old\Clients... E:\old\Clients?'; Want = 'E:\old\[FENCED-NAME]... E:\old\[FENCED-NAME]?' }
        @{ Line = 'C:\ClientsApp\x.exe "C:\My Clients\y.exe" E:\Clients.bak\z'; Want = 'C:\ClientsApp\x.exe "C:\My Clients\y.exe" E:\Clients.bak\z' }
    ) {
        Redact $Line (New-TestRules -RedactDirs 'D:/Clients') | Should -Be $Want
    }

    It 'cuts it in front of a typographic quote or the punctuation of Chinese and Japanese too: U+<Code>' -ForEach @(
        foreach ($code in '201D', '201C', '2019', '00AB', '00BB', '2026', '3002', '300D', 'FF0C', 'FF09') { @{ Code = $code } }
    ) {
        $mark = [string][char][Convert]::ToInt32($Code, 16)
        $r = New-TestRules -RedactDirs 'D:/Clients'
        Redact "E:\old\Clients${mark}x" $r | Should -Be "E:\old\[FENCED-NAME]${mark}x"
        Redact "E:\old\ClientsB${mark}x" $r | Should -Be "E:\old\ClientsB${mark}x"
    }

    It 'also takes a folder next to it whose name only starts the same, in case the name was listed one letter short' {
        Redact 'D:\Clients\x.pdf' (New-TestRules -RedactDirs 'D:/Client') | Should -Be '[FENCED]'
    }

    It 'finds a name with a space or an apostrophe in the forms a command line gives them: <Line>' -ForEach @(
        @{ Line = 'chrome.exe --app=file:///D:/Tax%20Returns/index.html'; Want = 'chrome.exe --app=file:///[FENCED]' }
        @{ Line = 'bash -c "/mnt/d/Tax\ Returns/run.sh"'; Want = 'bash -c "/mnt/d/[FENCED-NAME]"' }
        @{ Line = 'powershell -c "& ''D:\O''''Neil\sync.ps1''"'; Want = 'powershell -c "& ''[FENCED]"' }
        @{ Line = '"/mnt/d/Tax  Returns/run.sh" D:\ONeil\x'; Want = '"/mnt/d/Tax  Returns/run.sh" D:\ONeil\x' }
    ) {
        Redact $Line (New-TestRules -RedactDirs 'D:/Tax Returns', "D:/O'Neil") | Should -Be $Want
    }

    It 'finds a folder in a link, which may have any other character than a letter or digit as %XX: <Line>' -ForEach @(
        @{ Line = '"--folder-uri=file:///d%3A/Private/plan.md" -q'; Want = '"--folder-uri=file:///[FENCED]" -q' }  # VS Code
        @{ Line = '"--open=D%3A%5CPrivate%5Cplan.pdf" -q'; Want = '"--open=[FENCED]" -q' }
        @{ Line = '"?f=d%3a%2fprivate%2fplan.pdf"'; Want = '"?f=[FENCED]"' }
        @{ Line = '"file:///D:/M%C3%BCller%20&%20S%C3%B6hne/plan.pdf"'; Want = '"file:///[FENCED]"' }
        @{ Line = '"?f=D:/M%c3%bcller+%26+S%c3%b6hne/plan.pdf"'; Want = '"?f=[FENCED]"' }
        @{ Line = '"?f=E%3A%5COld%5CPrivate%5Cx" "E%3A%2FOld%2FPrivate"'; Want = '"?f=E%3A%5COld%5C[FENCED-NAME]" "E%3A%2FOld%2F[FENCED-NAME]"' }
        @{ Line = '"file:///D:/M%C3%B6ller/x" "D%3A%5CPublic%5Cx" "E%3A%5CPrivateer%5Cx" 5CPrivate/x'; Want = '"file:///D:/M%C3%B6ller/x" "D%3A%5CPublic%5Cx" "E%3A%5CPrivateer%5Cx" 5CPrivate/x' }
    ) {
        Redact $Line (New-TestRules -RedactDirs 'D:/Private', "D:/M$([char]0xFC)ller & S$([char]0xF6)hne") | Should -Be $Want
    }

    It 'leaves dates alone when a fenced folder is called like a year or a month: <Line>' -ForEach @(
        @{ Line = 'LastBoot: 12/31/2025 10:00:00, 01/12/2026 10:00:00'; Want = 'LastBoot: 12/31/2025 10:00:00, 01/12/2026 10:00:00' }
        @{ Line = 'LastBoot: 2025/12/31 10:00:00, 2026/01/12 10:00:00'; Want = 'LastBoot: 2025/12/31 10:00:00, 2026/01/12 10:00:00' }
        @{ Line = '"/mnt/e/Backup 2024/2025/x.pdf" "/mnt/e/Backup 2024/12/1-x.pdf"'; Want = '"/mnt/e/Backup 2024/[FENCED-NAME]" "/mnt/e/Backup 2024/[FENCED-NAME]"' }
        @{ Line = '"\Device\HarddiskVolume5\2025\x.pdf"'; Want = '"\Device\HarddiskVolume5\[FENCED-NAME]"' }
        @{ Line = '"E:\v1\2025\x.pdf" "/mnt/d/2024/2025/x.pdf"'; Want = '"E:\v1\[FENCED-NAME]" "/mnt/d/2024/[FENCED-NAME]"' }
    ) {
        Redact $Line (New-TestRules -RedactDirs 'D:/Taxes/2025', 'D:/Taxes/2025/12') | Should -Be $Want
    }

    It 'does so for a short name too' {
        $r = New-TestRules -RedactDirs 'D:/Tax', 'D:/Pro', 'D:/Dev'
        Redact '"/mnt/d/Tax/2025.pdf" \Device\HarddiskVolume3\Program Files\Taxonomy\x.exe' $r |
            Should -Be '"/mnt/d/[FENCED-NAME]" \Device\HarddiskVolume3\Program Files\Taxonomy\x.exe'
    }

    It 'keeps the paths in the profile when a fenced folder has the name of the user' {
        Redact 'C:\Users\jdoe\AppData\x.log E:\old\jdoe\x.log' (New-TestRules -RedactDirs 'D:/jdoe') | Should -Be '%USERPROFILE%\AppData\x.log E:\old\[FENCED-NAME]'
    }

    It 'finds the whole profile, when that is fenced, by the variable with the user name' {
        $line = '"C:\Users\%USERNAME%\Tax 2025\a.vbs" "C:\Users\${env:USERNAME}\b.vbs"'
        Redact $line (New-TestRules -RedactDirs 'C:/Users/jdoe') | Should -Be '"C:\Users\[FENCED-NAME]" "C:\Users\[FENCED-NAME]"'
        Redact $line (New-TestRules -RedactDirs 'D:/jdoe') | Should -Be $line
    }

    It 'finds a variable that stands for a fenced folder, or for a place in it, as tasks and startup entries keep it' {
        $r = New-TestRules -RedactDirs "$env:USERPROFILE/"
        foreach ($v in '%USERPROFILE%', '%APPDATA%', '%HOMEPATH%', '$env:userprofile', '${env:USERPROFILE}', '$HOME') {
            Redact "wscript.exe `"$v\Tax 2025\a.vbs`" -q" $r | Should -Be 'wscript.exe "[FENCED]" -q' -Because "$v is in the profile"
        }
        Redact '%windir%\y.exe $env:HOMESTEAD\z.exe' $r | Should -Be '%windir%\y.exe $env:HOMESTEAD\z.exe'
        Redact '"%USERPROFILE%\Music\a.mp3"' (New-TestRules -RedactDirs "$env:USERPROFILE/Private") | Should -Be '"%USERPROFILE%\Music\a.mp3"'
        $env:TEST_VAULT = 'X:\Vault'
        try { Redact '"%TEST_VAULT%\Tax\a.pdf"' (New-TestRules -Config ([pscustomobject]@{ fenced_drives = @('X:') })) | Should -Be '"[FENCED]"' }
        finally { Remove-Item Env:TEST_VAULT }
    }

    It 'does not reach into the next line, or touch an unfenced path with spaces' {
        $r = New-TestRules -RedactDirs 'D:/Clients'
        Redact "D:\Clients\a b.txt`r`nC:\Program Files\App One\a.exe stays" $r | Should -Be "[FENCED]`r`nC:\Program Files\App One\a.exe stays"
    }

    It 'treats the drive root <Root> as a fenced drive, and does not shred words that end in its letter' -ForEach @(
        @{ Root = 'D:/' }, @{ Root = 'D:' }, @{ Root = 'd:\' }, @{ Root = 'D' }
    ) {
        $r = New-TestRules -RedactDirs $Root
        Redact 'ProcessId: 4120 Enabled: True D:\Media\film.mkv' $r | Should -Be 'ProcessId: 4120 Enabled: True [FENCED]'
        @($r.ExcludedLetters) | Should -Be @('D')
    }

    It 'refuses a folder that can never match: <Json>' -ForEach @(
        @{ Json = '{"fenced_dirs": ["D:\taxes\returns"]}' }, @{ Json = '{"fenced_dirs": ["D:\backup\finance"]}' }, @{ Json = '{"fenced_dirs": [{"path": "D:/taxes"}]}' },
        @{ Json = '{"fenced_dirs": ["D:/taxes/*"]}' }, @{ Json = '{"fenced_dirs": ["D:taxes"]}' }, @{ Json = '{"fenced_dirs": ["~taxes"]}' },
        @{ Json = '{"fenced_dirs": ["taxes"]}' }, @{ Json = '{"fenced_dirs": ["%NOT_SET_HERE%"]}' }, @{ Json = '{"fenced_dirs": ["$env:OneDrive"]}' },
        @{ Json = '{"fenced_dirs": ["D:/Clients/%NOT_SET_HERE%"]}' }, @{ Json = '{"fenced_dirs": ["D:/$env:NOT_SET_HERE/x"]}' },
        @{ Json = '{"fenced_dirs": ["D:/%AB%"]}' }, @{ Json = '{"fenced_dirs": ["D:/%DATA_NOT_SET%2025"]}' },  # begin like an encoded letter
        @{ Json = '{"fenced_dirs": ["D:/Tax;E:/Private"]}' },  # two folders in one
        @{ Json = '{"fenced_dirs": [":OneDrive"]}' }, @{ Json = '{"fenced_dirs": ["/"]}' }  # what bash makes of "$env:OneDrive"; no folder at all
    ) {
        { New-TestRules -Config ($Json | ConvertFrom-Json) } | Should -Throw '*refusing to run*'
    }

    It 'accepts a folder written as <Json>' -ForEach @(
        @{ Json = '{"fenced_dirs": ["D:\\taxes\\returns"]}' }, @{ Json = '{"fenced_dirs": ["D:/taxes/returns"]}' }, @{ Json = '{"fenced_dirs": "D:/taxes/returns"}' }
    ) {
        Redact 'open D:\taxes\returns\2025.pdf' (New-TestRules -Config ($Json | ConvertFrom-Json)) | Should -Be 'open [FENCED]'
    }

    It 'accepts backslashes on the command line and spaces in a folder name' {
        Redact 'open D:\taxes\returns\2025.pdf' (New-TestRules -RedactDirs 'D:\taxes\returns') | Should -Be 'open [FENCED]'
        Redact 'open D:\My Clients\Acme\x.pdf' (New-TestRules -RedactDirs 'D:/My Clients/Acme') | Should -Be 'open [FENCED]'
        Redact 'open D:\50% off 20% tax\x.pdf' (New-TestRules -RedactDirs 'D:/50% off 20% tax') | Should -Be 'open [FENCED]'
        foreach ($name in 'M%C3%BCller', 'My%20Private%20Files', '%E6%97%A5%E6%9C%AC') {  # as copied from a link
            Redact "`"file:///D:/$name/x.html`"" (New-TestRules -RedactDirs "D:/$name") | Should -Be '"file:///[FENCED]"'
        }
        Redact 'open \\srv\share\Tax\x.pdf' (New-TestRules -RedactDirs '\\srv\share\Tax') | Should -Be 'open \\[FENCED]'
        Redact 'open /mnt/d/Tax/x.pdf' (New-TestRules -RedactDirs '/mnt/d/Tax') | Should -Be 'open /[FENCED]'
    }

    It 'takes <Fence> for the folder Windows makes of it' -ForEach @(
        @{ Fence = 'D:/Clients/Acme Inc.' }, @{ Fence = 'D:/Work/../Clients//Acme Inc/' }
    ) {
        Redact 'open D:\Clients\Acme Inc\x.pdf' (New-TestRules -RedactDirs $Fence) | Should -Be 'open [FENCED]'
    }

    It 'replaces the fenced leaf name in path context only' {
        $r = New-TestRules -RedactDirs 'D:/Clients/Acme'
        Redact 'copy in "E:\backup\Acme\x.zip" and E:\Acme' $r | Should -Be 'copy in "E:\backup\[FENCED-NAME]" and E:\[FENCED-NAME]'
        Redact 'Acme column stays' $r | Should -Be 'Acme column stays'
    }

    It 'expands ~ to the home folder, and the fenced pattern wins over %USERPROFILE%' {
        $r = New-TestRules -RedactDirs '~/Private'
        Redact 'C:\Users\jdoe\Private\diary.txt  C:\Users\jdoe\Music' $r | Should -Be '[FENCED]  %USERPROFILE%\Music'
    }

    It 'expands a variable in a fenced folder, as it is copied from a redacted report' {
        foreach ($fence in '%windir%', '%windir%\Logs') {
            Redact "`"$env:windir\Logs\CBS\CBS.log`"" (New-TestRules -RedactDirs $fence) | Should -Be '"[FENCED]"' -Because $fence
        }
    }

    It 'merges fenced_dirs from the config with -RedactDirs' {
        $cfg = [pscustomobject]@{ fenced_dirs = @('C:/Secret') }
        $r = New-TestRules -Config $cfg -RedactDirs 'D:/Other'
        Redact 'C:\Secret\a  D:\Other\b' $r | Should -Be '[FENCED]  [FENCED]'
    }
}

Describe 'Redact: names that PowerShell takes for equal or different by the language of the system' {
    It 'tells the wide space of Japanese input and the no-break space from an ordinary one: U+<Code>' -ForEach @(
        @{ Code = '3000' }, @{ Code = '00A0' }
    ) {
        $space = [string][char][Convert]::ToInt32($Code, 16)
        Redact "D:\Tax${space}2024\x.pdf  D:\Tax 2024\x.pdf" (New-TestRules -RedactDirs "D:/Tax${space}2024") | Should -Be '[FENCED]  D:\Tax 2024\x.pdf'
        Redact "C:\Users\J${space}Doe\x PC\J${space}Doe" (New-TestRules -UserName "J${space}Doe") | Should -Be '%USERPROFILE%\x PC\[USER]'
    }

    It 'hides both of two folders that sort as one, such as an accent in one character and in two' {
        $one, $two = "D:/M$([char]0xFC)ller", "D:/Mu$([char]0x308)ller"
        Redact "`"$one/x`" `"$two/x`"" (New-TestRules -RedactDirs $one, $two) | Should -Be '"[FENCED]" "[FENCED]"'
    }

    It 'finds an accent in one character and in two, whichever was listed' {
        $one, $two = "D:/M$([char]0xFC)ller", "D:/Mu$([char]0x308)ller"
        foreach ($listed in $one, $two) {
            Redact "`"$one/x`" `"$two/x`" D:/Muller/x" (New-TestRules -RedactDirs $listed) | Should -Be '"[FENCED]" "[FENCED]" D:/Muller/x'
        }
    }

    It 'takes I for i on a Turkish system too, where they are two letters' {
        $out = Invoke-InCulture 'tr-TR' {
            $r = New-TestRules -UserName 'ismail' -ComputerName 'PC-I1' -RedactDirs 'D:/Private', $env:windir -Config ([pscustomobject]@{ fenced_drives = @('I:') })
            Redact 'C:\USERS\ISMAIL\x pc-i1 "D:\PRIVATE\x" "%WINDIR%\x" "file:///i%3A/x"' $r
        }
        $out | Should -Be '%USERPROFILE%\x [HOST] "[FENCED]" "[FENCED]" "file:///[FENCED]"'
    }

    It 'finds a Turkish name in every case: <User>, system in <Culture>' -ForEach @(foreach ($c in 'en-US', 'tr-TR') {
            @{ Culture = $c; User = "$([char]0x130)smail"; Line = "ismail ISMAIL $([char]0x130)SMAIL" }
            @{ Culture = $c; User = "Y$([char]0x131)ld$([char]0x131)z"; Line = "YILDIZ y$([char]0x131)ld$([char]0x131)z yildiz" }
        }) {
        Invoke-InCulture $Culture { Redact $Line (New-TestRules -UserName $User) } | Should -Be '[USER] [USER] [USER]'
    }

    It 'leaves ordinary words alone on a Turkish system' {
        $word = "uygulama $([char]0xE7)al$([char]0x131)$([char]0x15F)$([char]0x131)yor, Event ID: 5 GUID: 1"
        Invoke-InCulture 'tr-TR' { Redact $word (New-TestRules -UserName 'Ali' -Config ([pscustomobject]@{ fenced_drives = @('D:') })) } | Should -Be $word
    }

    It 'takes i: for the drive I: on a Turkish system too, and refuses the other Turkish letter' {
        $out = Invoke-InCulture 'tr-TR' {
            $script:r = New-TestRules -Config ([pscustomobject]@{ fenced_drives = @('i:') })
            Redact 'I:\film.mkv  i:\film.mkv' $r
            { New-TestRules -Config ([pscustomobject]@{ fenced_drives = @("$([char]0x131):") }) } | Should -Throw '*is not a drive letter*'
        }
        $out | Should -Be '[FENCED]  [FENCED]'
        @($r.ExcludedLetters) | Should -Be @('I')
    }

    It 'takes a list with a folder on I: on a Turkish system' {
        # In a process of its own: PowerShell keeps the pattern of a -match as the first culture that used it made it.
        $file = Join-Path $TestDrive 'turkish.ps1'
        Set-Content -LiteralPath $file -Encoding ASCII -Value @(
            '[Threading.Thread]::CurrentThread.CurrentCulture = "tr-TR"', ". '$script:collect'"
            '$dirs = @(Expand-ListArg "D:/Tax,I:/Private,I:/" -Paths)', '"{0} folders" -f $dirs.Count'
            '$r = New-RedactionRules -RedactDirs $dirs', 'Redact "I:\Private\x" $r', '"drives: $($r.ExcludedLetters)"')
        $ErrorActionPreference = 'Continue'
        @(& (Get-Process -Id $PID).Path -NoProfile -ExecutionPolicy Bypass -File $file 2>&1 | ForEach-Object { "$_" }) | Should -Be @('3 folders', '[FENCED]', 'drives: I')
    }
}

Describe 'New-RedactionRules: fenced_drives normalisation' {
    It 'normalises <Entry> to drive letter X' -ForEach @(
        @{ Entry = 'x' }, @{ Entry = 'X:' }, @{ Entry = 'x:\' }, @{ Entry = ' X:/ ' }
    ) {
        $r = New-TestRules -Config ([pscustomobject]@{ fenced_drives = @($Entry) })
        @($r.ExcludedLetters) | Should -Be @('X')
        Redact 'X:\media\film.mkv  size' $r | Should -Be '[FENCED]  size'
        Redact 'volume X: is full' $r | Should -Be 'volume [FENCED] is full'
        # The normalisation exists so a bare X cannot redact every standalone letter X.
        Redact 'X marks the box' $r | Should -Be 'X marks the box'
    }

    It 'finds a path on a fenced drive in each way to write the drive: <Line>' -ForEach @(
        @{ Line = 'file:_X:\Tax Returns\2025.pdf'; Want = 'file:_[FENCED]' } # Defender
        @{ Line = '"/mnt/x/Tax Returns/run.sh" ok'; Want = '"[FENCED]" ok' }
        @{ Line = '--folder-uri "vscode-remote://wsl+ubuntu/mnt/x/Tax Returns"'; Want = '--folder-uri "vscode-remote://wsl+ubuntu[FENCED]"' }
        @{ Line = 'bash "/x/Tax Returns/run.sh"'; Want = 'bash "[FENCED]"' }
        @{ Line = '"\\nas\x$\Tax Returns\2025.pdf"'; Want = '"\\nas\[FENCED]"' }
        @{ Line = '7z.exe x E:\a.zip "-oX:\Tax Returns\out"'; Want = '7z.exe x E:\a.zip "-o[FENCED]"' }
        @{ Line = '"--folder-uri=file:///x%3A/Tax%20Returns" -q'; Want = '"--folder-uri=file:///[FENCED]" -q' } # VS Code
        @{ Line = '"?f=file%3A%2F%2F%2FX%3A%5CTax%20Returns%5C2025.pdf"'; Want = '"?f=file%3A%2F%2F%2F[FENCED]"' }
        @{ Line = 'index:/foo https://host/x/y bash /d/x/foo'; Want = 'index:/foo https://host/x/y bash /d/x/foo' }
        @{ Line = '?f=index%3A%2Ffoo&x=%3A%2Fbar 0x%3A/foo'; Want = '?f=index%3A%2Ffoo&x=%3A%2Fbar 0x%3A/foo' }
    ) {
        Redact $Line (New-TestRules -Config ([pscustomobject]@{ fenced_drives = @('X:') })) | Should -Be $Want
    }

    It 'leaves a word alone whose last letter is the one of the drive, also behind an accented letter' {
        $r = New-TestRules -Config ([pscustomobject]@{ fenced_drives = @('E:') })
        $words = "Dateigr$([char]0xF6)$([char]0xDF)e: 5 GB, size: 5 GB, $([char]0xFC)/e/x"
        Redact $words $r | Should -Be $words
        Redact 'volume E: (e:) /e/x' $r | Should -Be 'volume [FENCED] ([FENCED]) [FENCED]'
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
    It 'returns nothing when the config file does not exist' {
        Read-RedactionConfig (Join-Path $TestDrive 'absent.json') | Should -BeNullOrEmpty
    }

    It 'throws when the config file exists but is not JSON' {
        $p = Join-Path $TestDrive 'broken.json'
        Set-Content -Path $p -Value '{ fenced_dirs: [' -Encoding ASCII
        { Read-RedactionConfig $p } | Should -Throw '*refusing to run*'
    }

    It 'throws when the config parses but names no fence: <Content>' -ForEach @(
        @{ Content = '' }, @{ Content = '  ' }, @{ Content = 'null' }, @{ Content = '["D:/Private"]' }, @{ Content = '"D:/Private"' },
        @{ Content = '42' }, @{ Content = '{}' }, @{ Content = '{ "fenced_dir": ["D:/Private"] }' },
        @{ Content = '{ "fenced_dirs": ["D:/Private"], "fenced_drive": ["X:"] }' },
        @{ Content = '{ "fenced_dirs": ["D:/Private"], "fence_drives": ["X:"] }' }
    ) {
        $p = Join-Path $TestDrive 'shape.json'
        [IO.File]::WriteAllText($p, $Content)
        { Read-RedactionConfig $p } | Should -Throw '*refusing to run*'
    }

    It 'accepts one of the two keys alone, an empty list, and keys that belong to other tools: <Content>' -ForEach @(
        @{ Content = '{ "fenced_drives": ["Q:"] }'; Dirs = 0; Drives = 1 }
        @{ Content = '{ "fenced_dirs": [] }'; Dirs = 0; Drives = 0 }
        @{ Content = '{ "fenced_dirs": ["D:/Clients"], "other": 1 }'; Dirs = 1; Drives = 0 }
        @{ Content = '{ "Fenced_Dirs": ["D:/Clients"], "fenced_drives": ["Q:"], "note": "fenced" }'; Dirs = 1; Drives = 1 }
    ) {
        $p = Join-Path $TestDrive 'valid.json'
        [IO.File]::WriteAllText($p, $Content)
        $r = New-TestRules -Config (Read-RedactionConfig $p)
        @($r.LeafNames).Count | Should -Be $Dirs
        @($r.ExcludedLetters).Count | Should -Be $Drives
    }

    It 'fences a folder with an accented name from a config saved as UTF-8 without a BOM' {
        # Windows PowerShell 5.1 reads such a file as ANSI unless told otherwise.
        $name = 'M' + [char]0xFC + 'ller'
        $p = Join-Path $TestDrive 'utf8.json'
        [IO.File]::WriteAllText($p, '{"fenced_dirs": ["D:/Clients/' + $name + '"]}')
        Redact "open D:\Clients\$name\contract.pdf" (New-TestRules -Config (Read-RedactionConfig $p)) | Should -Be 'open [FENCED]'
    }

    It 'refuses a config with an accented name that is not saved as UTF-8' {
        $p = Join-Path $TestDrive 'ansi.json'
        [IO.File]::WriteAllBytes($p, [Text.Encoding]::GetEncoding(28591).GetBytes('{"fenced_dirs": ["D:/Clients/M' + [char]0xFC + 'ller"]}'))
        { New-TestRules -Config (Read-RedactionConfig $p) } | Should -Throw '*save the file as UTF-8*'
    }

    It 'parses a valid config' {
        $p = Join-Path $TestDrive 'ok.json'
        Set-Content -Path $p -Value '{ "fenced_dirs": ["D:/Clients"], "fenced_drives": ["Q:"] }' -Encoding ASCII
        $c = Read-RedactionConfig $p
        @($c.fenced_dirs) | Should -Be @('D:/Clients')
        @($c.fenced_drives) | Should -Be @('Q:')
    }
}

Describe 'Write-RedactionBanner' {
    BeforeAll {
        Mock Write-Host { $script:said = "$Object" }
        $configPath = 'C:\Users\jdoe\.claude\hooks\private_paths.json'
    }

    It 'says built-in only, and where a config would go, without printing the user name' {
        Write-RedactionBanner -Path $configPath -Config $null -RedactDirs $null -Rules (New-TestRules)
        $script:said | Should -Match 'built-in only'
        $script:said | Should -Match ([regex]::Escape('%USERPROFILE%\.claude\hooks\private_paths.json'))
        $script:said | Should -Not -Match '(?i)jdoe'
    }

    It 'counts what came from -RedactDirs and from the config, without printing the user name' {
        $cfg = [pscustomobject]@{ fenced_dirs = @('D:/Clients'); fenced_drives = @('Q:') }
        Write-RedactionBanner -Path $configPath -Config $cfg -RedactDirs 'D:/a', 'D:/b' -Rules (New-TestRules -Config $cfg)
        $script:said | Should -Not -Match 'built-in only'
        $script:said | Should -Match ([regex]::Escape('2 folder(s) from -RedactDirs'))
        $script:said | Should -Match ([regex]::Escape('1 folder(s) and 1 drive(s) from %USERPROFILE%'))
        $script:said | Should -Not -Match '(?i)jdoe'
    }

    It 'says when a folder does not exist, because a name that is not the one on disk hides nothing' {
        New-Item -ItemType Directory -Path (Join-Path $TestDrive "M$([char]0xFC)ller plans") | Out-Null
        $dirs = "$TestDrive/M$([char]0xFC)ller plans", "$TestDrive/Mu$([char]0x308)ller plans", '//nas.invalid/share/x'  # the same name in its other form, and a share
        Write-RedactionBanner -Path $configPath -RedactDirs $dirs -Rules (New-TestRules -RedactDirs $dirs)
        $script:said | Should -Not -Match 'NOT FOUND'
        $dirs += "$TestDrive/M$([char]0xFC)llerplans"
        Write-RedactionBanner -Path $configPath -RedactDirs $dirs -Rules (New-TestRules -RedactDirs $dirs)
        $script:said | Should -Match '4 folder\(s\) from -RedactDirs\. NOT FOUND: 1 of these folders'
        $script:said | Should -Match 'may not open it' -Because 'Test-Path says no for such a folder too, and its name is hidden'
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

    It 'keeps what a section printed before a throw, and flags the section in the index' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '97_partial' { 'kept C:\Users\jdoe\x'; throw 'no C:\Users\jdoe\y'; 'never printed' }
        $written = Get-Content (Join-Path $TestDrive '97_partial.txt') -Raw
        $written | Should -Match ([regex]::Escape('kept %USERPROFILE%\x'))
        $written | Should -Match ([regex]::Escape('SECTION ERROR (this section stopped here): no %USERPROFILE%\y'))
        $written | Should -Not -Match '(?i)jdoe|never printed'
        $script:index[0] | Should -Match 'SECTION ERROR$'
    }

    It 'loses only the statement that fails, not the rest of the section' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '95_statement' {
            $set = 'set before'
            Get-Item -LiteralPath $null -EA SilentlyContinue  # this error ignores -ErrorAction
            Get-NoSuchCommand -EA SilentlyContinue | Format-Table  # and so does a command that is not there
            "$set, printed after"
        }
        $written = Get-Content (Join-Path $TestDrive '95_statement.txt') -Raw
        $written | Should -Match '(?m)^set before, printed after\r?$'
        $written | Should -Match "(?m)^ERROR: .*'LiteralPath'" -Because 'the error must be told'
        $written | Should -Match "(?m)^ERROR: .*'Get-NoSuchCommand'"
        $script:index[0] | Should -Match '^95_statement\s+\d+ lines\s+\d+ ms$'
    }

    It 'redacts a name that Trunc would cut in half' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules -RedactDirs 'D:/Clients/Acme'
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '96_trunc' {
            Trunc 'Faulting application path: C:\Users\jdoe\AppData\tool.exe' 38
            Trunc 'logon by jdoe on JDOE-DESKTOP ok' 24
            Trunc 'Service path D:\Clients\Acme\billing\svc.exe' 24
            Trunc "a D:\Clients\Acme\b.exe`r`nModule:   ntdll.dll" 80
        }
        $written = Get-Content (Join-Path $TestDrive '96_trunc.txt') -Raw
        $written | Should -Match '%USERPROF'
        $written | Should -Not -Match '(?i)\\jd|jdoe|-DE|Clients'
        # Redacted before the line ends are collapsed, so a fenced path takes only its own line.
        $written | Should -Match ([regex]::Escape('a [FENCED] Module: ntdll.dll'))
    }

    It 'redacts before a long value is wrapped or a table cell is cut' {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules -RedactDirs 'D:/Private'
        $script:index = New-Object System.Collections.Generic.List[string]
        $path = 'D:\Private\' + ('a b ' * 80) + 'SECRET.exe'
        Section '94_wide' {
            [pscustomobject]@{ Resources = @("file:_$path") } | Format-List
            [pscustomobject]@{ Name = 'x' * 208; Path = $path } | Format-Table -AutoSize
            Write-Error "cannot open $path"
        }
        $written = Get-Content (Join-Path $TestDrive '94_wide.txt') -Raw
        $written | Should -Not -Match 'SECRET|D:\\P'
        @([regex]::Matches($written, '\[FENCED\]')).Count | Should -Be 3
    }

    It 'writes dates and numbers the same way on every system: <Culture>' -ForEach @(
        @{ Culture = 'en-US' }, @{ Culture = 'de-DE' }, @{ Culture = 'th-TH' }, @{ Culture = 'ar-SA' }
    ) {
        $OutDir = $TestDrive
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        $date = [datetime]'2027-01-02T15:04:05'
        $after = Invoke-InCulture $Culture {
            Section '93_culture' {
                '{0:yyyy-MM-dd} {1:N1}' -f $date, 1234.5
                [pscustomobject]@{ Date = $date; Number = 1.5; Back = [datetime]::Parse("$($date.ToString())") -eq $date } | Format-List
                "event texts in: $([Globalization.CultureInfo]::CurrentCulture.Name)"
            }
            '{0:N1}' -f 1.5
        }
        $written = Get-Content (Join-Path $TestDrive '93_culture.txt') -Raw
        $written | Should -Match '(?m)^2027-01-02 1,234\.5\r?$'
        $written | Should -Match '(?m)^Date +: 2027-01-02 15:04:05\r?$'
        $written | Should -Match '(?m)^Number : 1\.5\r?$'
        $written | Should -Match '(?m)^Back +: True\r?$'
        $written | Should -Match "event texts in: $Culture"
        $after | Should -Be (Invoke-InCulture $Culture { '{0:N1}' -f 1.5 }) -Because 'the setting must not outlive the section'
    }

    It 'writes into a folder whose name has brackets' {
        $OutDir = Join-Path $TestDrive 'out [2]'
        New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
        $Sections = $null
        $redaction = New-TestRules
        $script:index = New-Object System.Collections.Generic.List[string]
        Section '95_brackets' { 'x' }
        Test-Path -LiteralPath (Join-Path $OutDir '95_brackets.txt') | Should -BeTrue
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
