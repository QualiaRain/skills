# Pester 5 tests for the mouse-dpi PowerShell scripts: scripts/windows_pointer_check.ps1,
# scripts/smoke.ps1, install.ps1 and tools/build-pack.ps1. The pointer check reads the registry
# through Get-ItemProperty, which is mocked here; smoke.ps1 is run only down its no-Python path
# (plus its Get-LastLine helper, loaded from the script's AST); install.ps1 and build-pack.ps1 run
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
    }

    It 'Get-LastLine returns the last matching line, else the last non-blank line' {
        $text = "a`r`nVERDICT: one`r`nb`r`nVERDICT: two`r`nc`r`n`r`n"
        Get-LastLine $text 'VERDICT' | Should -Be 'VERDICT: two'
        Get-LastLine $text 'NOPE' | Should -Be 'c'
        Get-LastLine '' 'x' | Should -Be '(no output)'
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

    It 'fails the scrub gate on an extra -Markers hit' {
        $global:UvCalls = 0
        $f = New-PackFixture 'marker' '# owner handle: zq-example-handle'
        $out = & $f.Script -Source $f.Src -Markers 'zq-example-handle' | Out-String
        $LASTEXITCODE | Should -Be 1
        $out | Should -Match 'SCRUB GATE FAIL'
    }
}
