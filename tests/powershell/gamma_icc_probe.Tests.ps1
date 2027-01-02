# Pester 5 tests for the ICC parsing in skills/windows-display-fault-triage/scripts/gamma_icc_probe.ps1.
# The script is dot-sourced, which stops at its guard with only the byte-parsing functions defined:
# the gamma ramp, registry and Add-Type code runs only under 'run as a whole'. Profiles are synthetic byte arrays.

BeforeAll {
    . (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts\gamma_icc_probe.ps1')).Path

    function Set-BE32([byte[]]$b, [int]$o, [long]$v) {
        $b[$o] = [byte](($v -shr 24) -band 0xFF); $b[$o + 1] = [byte](($v -shr 16) -band 0xFF)
        $b[$o + 2] = [byte](($v -shr 8) -band 0xFF); $b[$o + 3] = [byte]($v -band 0xFF)
    }
    function Set-BE16([byte[]]$b, [int]$o, [int]$v) { $b[$o] = [byte](($v -shr 8) -band 0xFF); $b[$o + 1] = [byte]($v -band 0xFF) }
    function Set-Ascii([byte[]]$b, [int]$o, [string]$s) { $a = [Text.Encoding]::ASCII.GetBytes($s); [Array]::Copy($a, 0, $b, $o, $a.Length) }
    # Minimal v2 display profile: 128-byte header, tag table, a 'desc' tag and optionally a 'vcgt' tag.
    # $vcgt is $null, 'table' (3 channels x 4 16-bit entries: 0, 1/3, 2/3, 1) or 'formula'.
    function New-TestProfile([string]$vcgt) {
        $b = New-Object 'byte[]' 512
        Set-Ascii $b 12 'mntr'; Set-Ascii $b 16 'RGB '; Set-Ascii $b 20 'XYZ '
        $tags = if ($vcgt) { 2 } else { 1 }
        Set-BE32 $b 128 $tags
        Set-Ascii $b 132 'desc'; Set-BE32 $b 136 200; Set-BE32 $b 140 40
        Set-Ascii $b 200 'desc'; Set-BE32 $b 208 12; Set-Ascii $b 212 'Test Panel'
        if ($vcgt) {
            Set-Ascii $b 144 'vcgt'; Set-BE32 $b 148 256; Set-BE32 $b 152 100
            Set-Ascii $b 256 'vcgt'
            if ($vcgt -eq 'table') {
                Set-BE32 $b 264 0; Set-BE16 $b 268 3; Set-BE16 $b 270 4; Set-BE16 $b 272 2
                $vals = @(0, 21845, 43690, 65535)
                for ($c = 0; $c -lt 3; $c++) { for ($i = 0; $i -lt 4; $i++) { Set-BE16 $b (274 + ($c * 4 + $i) * 2) $vals[$i] } }
            } else {
                Set-BE32 $b 264 1
                # gamma 2.2 (0x00023333), min 0, max 1.0 (0x00010000) for each channel
                for ($c = 0; $c -lt 3; $c++) { Set-BE32 $b (268 + $c * 12) 0x00023333; Set-BE32 $b (272 + $c * 12) 0; Set-BE32 $b (276 + $c * 12) 0x00010000 }
            }
        }
        return , $b
    }
}

Describe 'gamma_icc_probe.ps1 byte readers' {
    It 'reads big-endian integers and s15Fixed16 numbers' {
        [byte[]]$b = 0x00, 0x01, 0x02, 0x03, 0x00, 0x02, 0x33, 0x33
        Read-BE32 $b 0 | Should -Be 66051
        Read-BE16 $b 2 | Should -Be 515
        S15F16 $b 4 | Should -Be 2.2
    }

    It 'reads a negative s15Fixed16 number (high bit set) instead of throwing' {
        [byte[]]$b = 0xFF, 0xFF, 0x00, 0x00, 0xFF, 0xFF, 0xF0, 0x00
        S15F16 $b 0 | Should -Be (-1)
        S15F16 $b 4 | Should -Be (-0.0625)
    }
}

Describe 'Get-RampMaxDeviation' {
    BeforeEach {
        $ramp = New-Object 'uint16[]' 768
        for ($c = 0; $c -lt 3; $c++) { for ($i = 0; $i -lt 256; $i++) { $ramp[$c * 256 + $i] = $i * 257 } }
    }

    It 'is 0 for an identity ramp' {
        Get-RampMaxDeviation $ramp | Should -Be 0
    }

    It 'finds the largest deviation in any channel, in either direction' {
        $ramp[128] += 200; $ramp[2 * 256 + 128] -= 300
        Get-RampMaxDeviation $ramp | Should -Be 300
    }
}

Describe 'Expand-ProfileList' {
    It 'splits the single comma-joined string that pwsh -File passes' {
        @(Expand-ProfileList @('a.icm,b.icc') $TestDrive) | Should -Be @('a.icm', 'b.icc')
    }

    It 'leaves one name and a real array alone' {
        @(Expand-ProfileList @('one.icm') $TestDrive) | Should -Be @('one.icm')
        @(Expand-ProfileList @('a.icm', 'b.icc') $TestDrive) | Should -Be @('a.icm', 'b.icc')
    }

    It 'keeps a name with a comma whole when that file exists, by path or in the colour directory' {
        $file = Join-Path $TestDrive 'left,right.icm'
        Set-Content -LiteralPath $file -Value 'x'
        @(Expand-ProfileList @($file) $env:TEMP) | Should -Be @($file)
        @(Expand-ProfileList @('left,right.icm') $TestDrive) | Should -Be @('left,right.icm')
    }
}

Describe 'gamma_icc_probe.ps1, run as a whole' {
    BeforeAll {
        $probe = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts\gamma_icc_probe.ps1')).Path
        # As on a system set to that language and region.
        function Invoke-InCulture([string]$Name, [scriptblock]$Script) {
            $thread = [Threading.Thread]::CurrentThread
            $before = $thread.CurrentCulture
            $thread.CurrentCulture = $Name
            try { & $Script } finally { $thread.CurrentCulture = $before }
        }
    }

    It 'finds a profile with [ ] in its name, and writes dates by the same calendar on every system' {
        $file = Join-Path $TestDrive 'Panel [sRGB].icm'
        [IO.File]::WriteAllBytes($file, (New-TestProfile 'table'))
        [IO.File]::SetLastWriteTime($file, [datetime]'2020-02-03')
        $out = Invoke-InCulture 'th-TH' { & $probe -Profiles $file | Out-String -Width 4096 }
        $out | Should -Match 'Panel \[sRGB\]\.icm: size=512 class=mntr'
        $out | Should -Match 'file mtime: 2020-02-03.00:00:00'
        $out | Should -Match '(?m)^  20\d\d-\d\d-\d\d.\d\d:\d\d:\d\d  HKCU\\Control Panel\\Desktop '
    }

    It 'finds a profile whose name is in capitals on a Turkish system, where I is not the capital of i' {
        Mock Get-ChildItem { [pscustomobject]@{ Name = 'NO SUCH PANEL.ICM'; LastWriteTime = [datetime]'2020-02-03' } } -ParameterFilter { "$Path" -like '*\spool\drivers\color' }
        Invoke-InCulture 'tr-TR' { & $probe | Out-String -Width 4096 } | Should -Match 'NO SUCH PANEL\.ICM : absent'
    }
}

Describe 'Format-IccProfile' {
    It 'reports header fields and the desc text' {
        $line = Format-IccProfile 'test.icm' (New-TestProfile $null)
        $line | Should -Match "test\.icm: size=512 class=mntr colorspace=RGB  pcs=XYZ  tags=1 desc='Test Panel'"
    }

    It 'says VCGT=none for a profile without a calibration curve' {
        Format-IccProfile 'a.icm' (New-TestProfile $null) | Should -Match 'VCGT=none'
    }

    It 'decodes a vcgt table and its first / mid / last points' {
        $line = Format-IccProfile 'b.icm' (New-TestProfile 'table')
        $line | Should -Match 'tags=2'
        $line | Should -Match 'VCGT=table channels=3 entries=4 entrySize=2'
        # Percent formatting is culture-dependent ("66.7%" or "66.7 %"), so allow an optional space.
        $line | Should -Match 'ch0: first=0[.,]0\s?%'
        $line | Should -Match 'ch2: first=0[.,]0\s?% mid=66[.,]7\s?% last=100[.,]0\s?%'
    }

    It 'decodes a vcgt formula' {
        $line = Format-IccProfile 'c.icm' (New-TestProfile 'formula')
        $line | Should -Match 'VCGT=formula R\(gamma=2[.,]2 min=0 max=1\) G\(gamma=2[.,]2 min=0 max=1\) B\(gamma=2[.,]2 min=0 max=1\)'
    }

    It 'decodes a vcgt formula with a negative min' {
        $b = New-TestProfile 'formula'
        Set-BE32 $b 272 4294963200   # 0xFFFFF000 = -0.0625
        Format-IccProfile 'd.icm' $b | Should -Match 'R\(gamma=2[.,]2 min=-0[.,]0625 max=1\)'
    }

    It 'decodes an 8-bit vcgt table per channel' {
        $b = New-TestProfile 'table'
        Set-BE16 $b 272 1
        [byte[]]$vals = 0, 85, 170, 255, 0, 85, 170, 255, 51, 85, 102, 204
        [Array]::Copy($vals, 0, $b, 274, $vals.Length)
        $line = Format-IccProfile 'e.icm' $b
        $line | Should -Match 'entrySize=1'
        $line | Should -Match 'ch0: first=0[.,]0\s?% mid=66[.,]7\s?% last=100[.,]0\s?%'
        $line | Should -Match 'ch2: first=20[.,]0\s?% mid=40[.,]0\s?% last=80[.,]0\s?%'
    }

    It 'reads an ICC v4 (mluc, UTF-16BE) description' {
        $b = New-TestProfile $null
        $text = [Text.Encoding]::BigEndianUnicode.GetBytes('Panel v4')
        Set-Ascii $b 200 'mluc'; Set-BE32 $b 208 1; Set-BE32 $b 212 12; Set-Ascii $b 216 'enUS'
        Set-BE32 $b 220 $text.Length; Set-BE32 $b 224 28
        [Array]::Copy($text, 0, $b, 228, $text.Length)
        Format-IccProfile 'f.icm' $b | Should -Match "desc='Panel v4'"
    }

    It 'rejects a file whose tag table cannot fit: <what>' -TestCases @(
        @{ what = 'empty file'; size = 0; tags = 0 }, @{ what = '2000 tags in 600 bytes'; size = 600; tags = 2000 }
    ) {
        param($what, $size, $tags)
        $b = New-Object 'byte[]' $size
        if ($size) { Set-BE32 $b 128 $tags }
        $line = @(Format-IccProfile 'x.icm' $b 2>&1)   # an error record would count as a second item
        $line.Count | Should -Be 1
        $line[0] | Should -Match "x\.icm: size=$size not a readable ICC profile"
    }
}
