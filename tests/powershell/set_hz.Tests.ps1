# Pester 5 tests for skills/windows-display-fault-triage/scripts/set_hz.ps1.
# The real script P/Invokes user32 through a DispMode class it compiles with Add-Type. Here Add-Type
# is mocked and a FAKE DispMode with the same shape is compiled first, so the script runs end to end
# against recorded calls and never touches the display.

BeforeAll {
    $setHz = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts\set_hz.ps1')).Path
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
public static class DispMode {
  public struct DEVMODE {
    public ushort dmSize; public uint dmFields; public uint dmBitsPerPel;
    public uint dmPelsWidth; public uint dmPelsHeight; public uint dmDisplayFrequency;
  }
  public static bool EnumOk = true;
  public static uint CurrentHz = 144;
  public static int TestRc = 0;
  public static List<uint> ChangeFlags = new List<uint>();
  public static List<uint> ChangeHz = new List<uint>();
  public static void Reset(bool enumOk, uint currentHz, int testRc) {
    EnumOk = enumOk; CurrentHz = currentHz; TestRc = testRc; ChangeFlags.Clear(); ChangeHz.Clear();
  }
  public static bool EnumDisplaySettingsW(string dev, int mode, ref DEVMODE dm) {
    if (!EnumOk) { return false; }
    dm.dmPelsWidth = 2560; dm.dmPelsHeight = 1440; dm.dmBitsPerPel = 32; dm.dmDisplayFrequency = CurrentHz;
    return true;
  }
  public static int ChangeDisplaySettingsExW(string dev, ref DEVMODE dm, IntPtr hwnd, uint flags, IntPtr param) {
    ChangeFlags.Add(flags); ChangeHz.Add(dm.dmDisplayFrequency);
    if (flags == 2) { return TestRc; }
    CurrentHz = dm.dmDisplayFrequency;
    return 0;
  }
}
'@
}

Describe 'set_hz.ps1 parameters' {
    It '-Hz is a mandatory [int]' {
        $p = (Get-Command $setHz).Parameters['Hz']
        $p.ParameterType | Should -Be ([int])
        @($p.Attributes | Where-Object { $_ -is [System.Management.Automation.ParameterAttribute] -and $_.Mandatory }).Count | Should -Be 1
    }
}

Describe 'set_hz.ps1 mutation gates (fake DispMode)' {
    BeforeAll {
        Mock Add-Type {}
        Mock Start-Sleep {}
    }

    It 'refuses to change anything when the current mode cannot be read' {
        [DispMode]::Reset($false, 144, 0)
        { & $setHz -Hz 120 } | Should -Throw '*not changing anything*'
        [DispMode]::ChangeFlags.Count | Should -Be 0
    }

    It 'runs CDS_TEST first, then one dynamic (flags 0, not saved) change to the requested rate' {
        [DispMode]::Reset($true, 144, 0)
        $out = & $setHz -Hz 120 | Out-String
        @([DispMode]::ChangeFlags) | Should -Be @(2, 0)
        @([DispMode]::ChangeHz) | Should -Be @(120, 120)
        $out | Should -Match 'Current: ok=True 2560x1440 @ 144 Hz'
        $out | Should -Match "Restore with: & '.*set_hz\.ps1' -Hz 144"
        $out | Should -Match 'Now: 2560x1440 @ 120 Hz'
    }

    It 'makes no real change when CDS_TEST rejects the mode' {
        [DispMode]::Reset($true, 144, -2)
        $out = & $setHz -Hz 999 | Out-String
        @([DispMode]::ChangeFlags) | Should -Be @(2)
        $out | Should -Match 'CDS_TEST for 999 Hz -> -2'
        $out | Should -Not -Match 'ChangeDisplaySettingsEx ->'
    }
}
