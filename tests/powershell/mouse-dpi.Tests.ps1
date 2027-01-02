# Pester 5 tests for the mouse-dpi PowerShell scripts: scripts/windows_pointer_check.ps1,
# scripts/smoke.ps1, install.ps1 and tools/build-pack.ps1. The pointer check reads the registry
# through Get-ItemProperty, which is mocked here; smoke.ps1 runs with stub python/py/uv .cmd files
# first on PATH (its Get-LastLine helper is loaded from the script's AST); install.ps1 and build-pack.ps1 run
# against folders in TestDrive, with `uv` replaced by a stub so no Python or network is needed.

BeforeAll {
    $mouseDir = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\mouse-dpi')).Path
    $pointerCheck = Join-Path $mouseDir 'scripts\windows_pointer_check.ps1'
    $smoke = Join-Path $mouseDir 'scripts\smoke.ps1'
    $install = Join-Path $mouseDir 'install.ps1'
    $buildPack = Join-Path $mouseDir 'tools\build-pack.ps1'
}

Describe 'windows_pointer_check.ps1' {
    BeforeAll {
        # Values the mocked registry read returns; a missing name makes Get-ItemProperty throw.
        $global:PointerTestValues = @{}
        Mock Get-ItemProperty {
            $n = @($Name)[0]
            if (-not $global:PointerTestValues.ContainsKey($n)) { throw "property $n does not exist" }
            $o = New-Object psobject
            $o | Add-Member -MemberType NoteProperty -Name $n -Value $global:PointerTestValues[$n]
            $o
        }
    }
    AfterAll { Remove-Variable -Name PointerTestValues -Scope Global -ErrorAction SilentlyContinue }

    It 'exits 0 with a clean verdict at 10 / EPP off' {
        $global:PointerTestValues = @{ MouseSensitivity = '10'; MouseSpeed = '0'; MouseThreshold1 = '0'; MouseThreshold2 = '0' }
        $out = & $pointerCheck | Out-String
        $LASTEXITCODE | Should -Be 0
        $out | Should -Match 'MouseSensitivity=10 \(notch 6/11, x1\)'
        $out | Should -Match 'VERDICT: clean'
    }

    It 'exits 1 and prints the multiplier for an off-centre slider' {
        $global:PointerTestValues = @{ MouseSensitivity = '4'; MouseSpeed = '0'; MouseThreshold1 = '0'; MouseThreshold2 = '0' }
        $out = & $pointerCheck | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'notch 3/11, x0\.25'
        $out | Should -Match 'effective 0[.,]25 x DPI'
        $out | Should -Match 'VERDICT: pointer speed is not 1:1'
    }

    It 'exits 1 when Enhance Pointer Precision is on' {
        $global:PointerTestValues = @{ MouseSensitivity = '10'; MouseSpeed = '1'; MouseThreshold1 = '6'; MouseThreshold2 = '10' }
        $out = & $pointerCheck | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'VERDICT: Enhance Pointer Precision is ON'
    }

    It 'names an off-ladder value as non-standard' {
        $global:PointerTestValues = @{ MouseSensitivity = '11'; MouseSpeed = '0'; MouseThreshold1 = '0'; MouseThreshold2 = '0' }
        $out = & $pointerCheck | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'non-standard value, not on the slider ladder'
    }

    It 'exits 2 when MouseSensitivity cannot be read' {
        $global:PointerTestValues = @{ MouseSpeed = '0'; MouseThreshold1 = '0'; MouseThreshold2 = '0' }
        $out = & $pointerCheck | Out-String
        $LASTEXITCODE | Should -Be 2
        $out | Should -Match 'VERDICT: FAIL - could not read MouseSensitivity'
    }
}

Describe 'smoke.ps1' {
    BeforeAll {
        # Load the Get-LastLine helper on its own, from the script's AST, without running the script.
        $ast = [System.Management.Automation.Language.Parser]::ParseFile($smoke, [ref]$null, [ref]$null)
        $fn = $ast.Find({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-LastLine' }, $true)
        . ([scriptblock]::Create($fn.Extent.Text))

        # Run smoke.ps1 with stub commands: @{ python = '<batch lines>' } becomes python.cmd on PATH.
        function Invoke-SmokeWithStubs([hashtable]$stubs) {
            $bin = Join-Path $TestDrive ('bin-' + [guid]::NewGuid().ToString('N'))
            New-Item -ItemType Directory -Path $bin | Out-Null
            foreach ($name in $stubs.Keys) { Set-Content (Join-Path $bin "$name.cmd") ("@echo off`r`n" + $stubs[$name]) }
            $oldPath = $env:PATH
            try {
                $env:PATH = $bin + ';' + $oldPath
                return @(& $smoke | ForEach-Object { "$_" } | Where-Object { $_.Trim() -ne '' })
            } finally { $env:PATH = $oldPath }
        }
        $storeStub = "echo Python was not found; run without arguments to install from the Microsoft Store`r`nexit /b 9009"
        $uvSkip = "echo VERDICT: SKIP - no HID++ device answered on any 0xFF00 / 0xFF43 interface (probe list above)`r`nexit /b 2"
    }

    It 'Get-LastLine returns the last matching line, else the last non-blank line' {
        $text = "a`r`nVERDICT: one`r`nb`r`nVERDICT: two`r`nc`r`n`r`n"
        Get-LastLine $text 'VERDICT' | Should -Be 'VERDICT: two'
        Get-LastLine $text 'NOPE' | Should -Be 'c'
        Get-LastLine '' 'x' | Should -Be '(no output)'
        Get-LastLine 'the only line' 'NOPE' | Should -Be 'the only line'
    }

    It 'passes over a python that does not run and uses py' {
        $lines = Invoke-SmokeWithStubs @{ python = $storeStub; python3 = $storeStub; py = 'exit /b 0'; uv = $uvSkip }
        @($lines -match '--help on all 5 scripts')[0] | Should -Match '^PASS'
        @($lines -match 'Python was not found').Count | Should -Be 0
    }

    It 'says there is no Python when every candidate is a stub' {
        $lines = Invoke-SmokeWithStubs @{ python = $storeStub; python3 = $storeStub; py = $storeStub; uv = $uvSkip }
        $LASTEXITCODE | Should -Be 1
        $lines[-2] | Should -Be 'SUMMARY: 0 pass, 1 fail, 0 skip'
        $lines[-1] | Should -Match '^VERDICT: FAIL - no Python on PATH'
    }

    It 'reports a mouse that answered but failed its DPI read as FAIL' {
        $uv = "echo VERDICT: FAIL - a HID++ device answered but no DPI feature replied. Errors: 0x2202 fn5`r`nexit /b 2"
        $lines = Invoke-SmokeWithStubs @{ python = 'exit /b 0'; uv = $uv }
        $LASTEXITCODE | Should -Be 1
        @($lines -match 'logi_dpi read')[0] | Should -Match '^FAIL.*VERDICT: FAIL - a HID\+\+ device answered'
        ($lines -join ' ') | Should -Match 'logi_dpi FAIL while a game is running.*run it again'
    }

    It 'keeps SKIP when no Logitech mouse answered, and counts that single SKIP' -TestCases @(
        @{ Text = 'VERDICT: SKIP - no HID++ device answered on any 0xFF00 / 0xFF43 interface (probe list above)' }
        @{ Text = 'VERDICT: FAIL - a HID++ device answered but it has no DPI feature (a keyboard, say), and no Logitech mouse did' }
    ) {
        param($Text)
        $lines = Invoke-SmokeWithStubs @{ python = 'exit /b 0'; uv = "echo $Text`r`nexit /b 2" }
        @($lines -match 'logi_dpi read')[0] | Should -Match '^SKIP'
        @($lines -match '^SUMMARY')[0] | Should -Match '^SUMMARY: \d+ pass, \d+ fail, 1 skip$'
    }

    It 'with no Python on PATH prints SUMMARY then a FAIL verdict as its last line and exits 1' {
        Mock Get-Command { $null } -ParameterFilter { @($Name)[0] -in @('python', 'python3', 'py') }
        $lines = @(& $smoke | Where-Object { "$_".Trim() -ne '' })
        $LASTEXITCODE | Should -Be 1
        $lines[-2] | Should -Be 'SUMMARY: 0 pass, 1 fail, 0 skip'
        $lines[-1] | Should -Match '^VERDICT: FAIL - no Python on PATH'
    }
}

Describe 'install.ps1 (mouse-dpi)' {
    It 'copies the skill, without tools/ or install.ps1, and is re-runnable' {
        $target = Join-Path $TestDrive 'skills\mouse-dpi'
        & $install -Target $target | Out-Null
        & $install -Target $target | Out-Null
        Test-Path (Join-Path $target 'SKILL.md') | Should -BeTrue
        Test-Path (Join-Path $target 'scripts\smoke.ps1') | Should -BeTrue
        Test-Path (Join-Path $target 'scripts\scripts') | Should -BeFalse
        Test-Path (Join-Path $target 'tools') | Should -BeFalse
        Test-Path (Join-Path $target 'install.ps1') | Should -BeFalse
    }

    It 'keeps a baseline.md that is already installed, and brings one along on a first install' {
        $clone = Join-Path $TestDrive 'clone'
        Copy-Item $mouseDir $clone -Recurse
        Set-Content (Join-Path $clone 'baseline.md') 'clone copy, stale'
        $target = Join-Path $TestDrive 'kept\mouse-dpi'
        & (Join-Path $clone 'install.ps1') -Target $target | Out-Null
        Get-Content (Join-Path $target 'baseline.md') | Should -Be 'clone copy, stale'
        Set-Content (Join-Path $target 'baseline.md') 'installed copy, newer'
        Set-Content (Join-Path $target 'SKILL.md') 'outdated'
        & (Join-Path $clone 'install.ps1') -Target $target | Out-Null
        Get-Content (Join-Path $target 'baseline.md') | Should -Be 'installed copy, newer'
        Get-Content (Join-Path $target 'SKILL.md') | Should -Not -Be 'outdated'
    }

    It 'keeps what was added to <File>, next to the new one' -ForEach @(@{ File = 'games.md' }, @{ File = 'scripts\sens_calc.py' }) {
        $target = Join-Path $TestDrive "added\$(Split-Path $File -Leaf)"
        & $install -Target $target | Out-Null
        & $install -Target $target | Out-Null
        @(Get-ChildItem $target -Recurse -Filter '*.old-*').Count | Should -Be 0 -Because 'nothing was added yet'
        Add-Content (Join-Path $target $File) '# my own row'
        $out = & $install -Target $target | Out-String
        $kept = @(Get-ChildItem $target -Recurse -Filter '*.old-*')
        $kept.Count | Should -Be 1
        $out | Should -Match ([regex]::Escape($kept[0].Name))
        Get-Content $kept[0].FullName -Raw | Should -Match '# my own row'
        Get-Content (Join-Path $target $File) -Raw | Should -BeExactly (Get-Content (Join-Path $mouseDir $File) -Raw)
    }

    It 'takes [ ] in the path of either folder as it is written' {
        $clone = Join-Path $TestDrive 'clone [a]'
        New-Item -ItemType Directory -Path $clone | Out-Null
        Get-ChildItem $mouseDir | Copy-Item -Destination $clone -Recurse
        $target = Join-Path $TestDrive 'skills [b]\mouse-dpi'
        $to = Join-Path $target 'baseline.md'
        & (Join-Path $clone 'install.ps1') -Target $target | Out-Null
        Test-Path -LiteralPath (Join-Path $target 'scripts\smoke.ps1') | Should -BeTrue
        Set-Content -LiteralPath (Join-Path $clone 'baseline.md') 'clone copy'
        Set-Content -LiteralPath $to 'installed copy'
        & (Join-Path $clone 'install.ps1') -Target $target | Out-Null
        Get-Content -LiteralPath $to | Should -Be 'installed copy'
    }

    It 'prints a verify command for the PowerShell it runs in' {
        $exe = if ($PSVersionTable.PSEdition -eq 'Core') { 'pwsh' } else { 'powershell' }
        & $install -Target (Join-Path $TestDrive 'verify\mouse-dpi') | Out-String | Should -Match "(?m)^verify: $exe "
    }

    It 'refuses to run from a folder with no SKILL.md' {
        $lone = Join-Path $TestDrive 'lone'
        New-Item -ItemType Directory -Path $lone | Out-Null
        Copy-Item $install $lone
        { & (Join-Path $lone 'install.ps1') -Target (Join-Path $TestDrive 'never') } | Should -Throw '*SKILL.md not found*'
        Test-Path (Join-Path $TestDrive 'never') | Should -BeFalse
    }
}

Describe 'tools/build-pack.ps1' {
    BeforeAll {
        # Stub for `uv run --with pyyaml python - SKILL.md`: records the call and reports success.
        function global:uv { $global:UvCalls++; $input | Out-Null; $global:LASTEXITCODE = 0; 'FRONTMATTER GATE PASS: (stub)' }
        function New-PackFixture([string]$name, [string]$extraText) {
            $root = Join-Path $TestDrive $name
            $repo = Join-Path $root 'repo'
            $src = Join-Path $root 'src'
            New-Item -ItemType Directory -Force -Path (Join-Path $repo 'tools'), (Join-Path $src 'scripts\__pycache__') | Out-Null
            Copy-Item $buildPack (Join-Path $repo 'tools')
            Set-Content (Join-Path $repo 'LICENSE') 'license text'
            Set-Content (Join-Path $repo 'stale.txt') 'left over from an earlier build'
            Set-Content (Join-Path $src 'SKILL.md') "---`nname: mouse-dpi`n---`nbody"
            Set-Content (Join-Path $src 'scripts\a.py') "print('hi')`n$extraText"
            Set-Content (Join-Path $src 'scripts\__pycache__\a.cpython-312.pyc') 'x'
            Set-Content (Join-Path $src 'baseline.md') 'owner personal data'
            return @{ Repo = $repo; Src = $src; Script = (Join-Path $repo 'tools\build-pack.ps1') }
        }
    }
    AfterAll {
        Remove-Item Function:\uv -ErrorAction SilentlyContinue
        Remove-Variable -Name UvCalls -Scope Global -ErrorAction SilentlyContinue
    }

    It 'builds a clean pack: copies the skill, drops personal and generated files, passes both gates' {
        $global:UvCalls = 0
        $f = New-PackFixture 'clean' ''
        $out = & $f.Script -Source $f.Src | Out-String
        $out | Should -Match 'SCRUB GATE PASS'
        $out | Should -Match 'pack built at'
        $global:UvCalls | Should -Be 1
        Test-Path (Join-Path $f.Repo 'SKILL.md') | Should -BeTrue
        Test-Path (Join-Path $f.Repo 'scripts\a.py') | Should -BeTrue
        Test-Path (Join-Path $f.Repo 'LICENSE') | Should -BeTrue
        Test-Path (Join-Path $f.Repo 'tools\build-pack.ps1') | Should -BeTrue
        Test-Path (Join-Path $f.Repo 'baseline.md') | Should -BeFalse
        Test-Path (Join-Path $f.Repo 'stale.txt') | Should -BeFalse
        Test-Path (Join-Path $f.Repo 'scripts\__pycache__') | Should -BeFalse
        Get-Content (Join-Path $f.Repo '.gitignore') | Should -Contain 'baseline.md'
    }

    It 'fails the scrub gate (exit 1, frontmatter gate not run) on a personal path' {
        $global:UvCalls = 0
        $f = New-PackFixture 'dirty' '# see C:\Users\someone\notes.txt'
        $out = & $f.Script -Source $f.Src | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
        $out | Should -Match 'a\.py:2'
        $global:UvCalls | Should -Be 0
    }

    It 'also copies and scans a hidden file, and one with [ ] in its name' {
        $f = New-PackFixture 'odd-files' ''
        $personal = 'copied from C:\Users\alice\games'
        Set-Content -LiteralPath (Join-Path $f.Src 'games [old].md') $personal
        Set-Content -LiteralPath (Join-Path $f.Src 'notes.md') $personal
        (Get-Item (Join-Path $f.Src 'notes.md')).Attributes = 'Hidden'
        $out = & $f.Script -Source $f.Src | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match ([regex]::Escape('games [old].md:1'))
        $out | Should -Match ([regex]::Escape('notes.md:1'))
    }

    It 'does not scan the .git file of a linked worktree, which is hidden and holds a path of this machine' {
        $f = New-PackFixture 'worktree' ''
        Set-Content (Join-Path $f.Repo '.git') 'gitdir: C:/Users/alice/clone/.git/worktrees/pack'
        (Get-Item (Join-Path $f.Repo '.git') -Force).Attributes = 'Hidden'
        $out = & $f.Script -Source $f.Src | Out-String
        $LASTEXITCODE | Should -Be 0
        $out | Should -Match 'SCRUB GATE PASS'
    }

    It 'scans a repo that itself sits below a folder named tools' {
        $f = New-PackFixture 'tools\dirty' '# see C:\Users\someone\notes.txt'
        $out = & $f.Script -Source $f.Src | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
        $f = New-PackFixture 'tools\clean' ''
        & $f.Script -Source $f.Src | Out-String | Should -Match 'SCRUB GATE PASS \([1-9]'
    }

    It 'fails the scrub gate on an extra -Markers hit' {
        $global:UvCalls = 0
        $f = New-PackFixture 'marker' '# owner handle: zq-example-handle'
        $out = & $f.Script -Source $f.Src -Markers 'zq-example-handle' | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
    }

    It 'checks every marker of the documented -File ... -Markers a,b form' {
        $f = New-PackFixture 'markers' "# by zq-handle-one`n# on ZQHOST2"
        $out = & (Get-Process -Id $PID).Path -NoProfile -File $f.Script -Source $f.Src -Markers 'zq-handle-one,ZQHOST2' | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
        $out | Should -Match '\[zq-handle-one\]'
        $out | Should -Match '\[ZQHOST2\]'
    }

    It 'finds a marker written in the other case on a Turkish system, where I is not the capital of i' {
        $f = New-PackFixture 'turkish' '# simon, PC-IRIS, izmir'
        $thread = [Threading.Thread]::CurrentThread
        $before = $thread.CurrentCulture
        $thread.CurrentCulture = 'tr-TR'
        try { $out = & $f.Script -Source $f.Src -Markers 'SIMON', 'pc-iris', "$([char]0x130)zmir", 'nobody' | Out-String } finally { $thread.CurrentCulture = $before }
        $LASTEXITCODE | Should -Be 1
        foreach ($m in 'SIMON', 'pc-iris', "$([char]0x130)zmir") { [regex]::Matches($out, "a\.py:2 \[$m\]").Count | Should -Be 1 -Because $m }
        $out | Should -Not -Match '\[nobody\]'
    }

    It 'fails on a file that is not UTF-8, because a marker would not be found in it: <What>' -TestCases @(
        @{ What = 'ANSI'; Start = @(); Page = 28591; Text = "# M$([char]0xFC)ller`n" }
        @{ What = 'ANSI with the accent in the last byte'; Start = @(); Page = 28591; Text = "# by Jos$([char]0xE9)" }
        @{ What = 'ANSI behind the byte order mark of UTF-8'; Start = 0xEF, 0xBB, 0xBF; Page = 28591; Text = "# M$([char]0xFC)ller`n" }
        @{ What = 'UTF-16 without a byte order mark'; Start = @(); Page = 1200; Text = 'zq-handle-one' }
        @{ What = 'UTF-16 added to ASCII text, as >> does in Windows PowerShell'; Start = 0x23, 0x20, 0x61, 0x0D, 0x0A; Page = 1200; Text = 'zq-handle-one' }
    ) {
        param($What, $Start, $Page, $Text)
        $f = New-PackFixture 'notutf8' ''
        [IO.File]::WriteAllBytes((Join-Path $f.Src 'scripts\a.py'), [byte[]](@($Start) + [Text.Encoding]::GetEncoding($Page).GetBytes($Text)))
        $out = & $f.Script -Source $f.Src -Markers "M$([char]0xFC)ller", "Jos$([char]0xE9)", 'zq-handle-one' | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
        $out | Should -Match 'scripts.a\.py'
    }

    It 'reads a UTF-8 file with and without a byte order mark, and an empty one' {
        $f = New-PackFixture 'utf8' ''
        $py = Join-Path $f.Src 'scripts\a.py'
        foreach ($mark in $false, $true) {
            [IO.File]::WriteAllText($py, "# M$([char]0xFC)ller", (New-Object Text.UTF8Encoding $mark))
            & $f.Script -Source $f.Src -Markers 'nobody' | Out-String | Should -Match 'SCRUB GATE PASS'
            & $f.Script -Source $f.Src -Markers "M$([char]0xFC)LLER" | Out-String | Should -Match 'a\.py:1 \['
        }
        [IO.File]::WriteAllBytes($py, [byte[]]@())
        & $f.Script -Source $f.Src -Markers 'nobody' | Out-String | Should -Match 'SCRUB GATE PASS'
    }

    It 'passes the scrub gate when none of several markers is present' {
        $f = New-PackFixture 'nomarkers' ''
        & $f.Script -Source $f.Src -Markers 'zq-handle-one,ZQHOST2' | Out-String | Should -Match 'SCRUB GATE PASS'
    }

    It 'fails the scrub gate on a home folder or share written as <Text>' -TestCases @(
        @{ Name = 'fwd'; Text = '# see C:/Users/someone/notes.txt' }
        @{ Name = 'esc'; Text = 'p = "C:\\Users\\someone\\x"' }
        @{ Name = 'bash'; Text = 'cd /c/Users/someone2/x' }
        @{ Name = 'end'; Text = 'home is C:\Users\someone' }
        @{ Name = 'unc'; Text = 'copy \\nas.local\media\x' }
    ) {
        param($Name, $Text)
        $f = New-PackFixture $Name $Text
        $out = & $f.Script -Source $f.Src | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
    }

    It 'passes the scrub gate on placeholders and environment variables' {
        $f = New-PackFixture 'placeholder' "# C:\Users\<you>\x`n# %LOCALAPPDATA%\LGHUB\settings.db`n# \\.\DISPLAY1"
        & $f.Script -Source $f.Src | Out-String | Should -Match 'SCRUB GATE PASS'
    }

    It 'refuses when the source is the folder it would clear, inside it, or around it, and deletes nothing' {
        $f = New-PackFixture 'same' ''
        $tools = Join-Path $f.Src 'tools'
        New-Item -ItemType Directory -Path $tools | Out-Null
        Copy-Item $buildPack $tools
        $inner = Join-Path $f.Src 'inner'
        New-Item -ItemType Directory -Path $inner | Out-Null
        Set-Content (Join-Path $inner 'SKILL.md') 'inner skill'
        $outer = Split-Path -Parent $f.Src
        Set-Content (Join-Path $outer 'SKILL.md') 'outer skill'
        foreach ($s in @($f.Src, ($f.Src.ToUpper() + '\'), $inner, $outer)) {
            { & (Join-Path $tools 'build-pack.ps1') -Source $s } | Should -Throw '*same folder*'
        }
        Get-Content (Join-Path $f.Src 'baseline.md') | Should -Be 'owner personal data'
        Test-Path (Join-Path $f.Src 'SKILL.md') | Should -BeTrue
        Test-Path (Join-Path $f.Src 'scripts\a.py') | Should -BeTrue
        Get-Content (Join-Path $inner 'SKILL.md') | Should -Be 'inner skill'
    }

    It 'refuses when the source is a junction to the folder it would clear' {
        $f = New-PackFixture 'junction' ''
        $tools = Join-Path $f.Src 'tools'
        New-Item -ItemType Directory -Path $tools | Out-Null
        Copy-Item $buildPack $tools
        $link = Join-Path (Split-Path -Parent $f.Src) 'installed'
        New-Item -ItemType Junction -Path $link -Value $f.Src | Out-Null
        try {
            { & (Join-Path $tools 'build-pack.ps1') -Source $link } | Should -Throw '*same folder*'
        } finally { [IO.Directory]::Delete($link) }
        Get-Content (Join-Path $f.Src 'baseline.md') | Should -Be 'owner personal data'
        Test-Path (Join-Path $f.Src 'SKILL.md') | Should -BeTrue
        @(Get-ChildItem $tools -Force).Count | Should -Be 1
    }
}
