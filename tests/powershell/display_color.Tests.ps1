# Pester 5 tests for skills/windows-display-fault-triage/scripts/display_color.ps1.
# Add-Type is mocked and a FAKE DC2 (same structs, fake static methods) is compiled instead, so the
# script runs against three made-up display paths and never calls QueryDisplayConfig. Get-ChildItem is
# mocked so the registry sections read nothing.
# The fake returns rc=31 for any device-info call whose header type/size/adapter/id is wrong: that is what the
# real API does when the nested-struct copy footgun (see the script's header) zeroes the header.

BeforeAll {
    $displayColor = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts\display_color.ps1')).Path
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class DC2 {
  [StructLayout(LayoutKind.Sequential)] public struct LUID { public uint LowPart; public int HighPart; }
  [StructLayout(LayoutKind.Sequential)] public struct RATIONAL { public uint Numerator; public uint Denominator; }
  [StructLayout(LayoutKind.Sequential)] public struct PATH_SOURCE_INFO { public LUID adapterId; public uint id; public uint modeInfoIdx; public uint statusFlags; }
  [StructLayout(LayoutKind.Sequential)] public struct PATH_TARGET_INFO { public LUID adapterId; public uint id; public uint modeInfoIdx; public uint outputTechnology; public uint rotation; public uint scaling; public RATIONAL refreshRate; public uint scanLineOrdering; public int targetAvailable; public uint statusFlags; }
  [StructLayout(LayoutKind.Sequential)] public struct PATH_INFO { public PATH_SOURCE_INFO sourceInfo; public PATH_TARGET_INFO targetInfo; public uint flags; }
  [StructLayout(LayoutKind.Sequential)] public struct MODE_INFO { public uint infoType; public uint id; public LUID adapterId; [MarshalAs(UnmanagedType.ByValArray, SizeConst=48)] public byte[] raw; }
  [StructLayout(LayoutKind.Sequential)] public struct HEADER { public uint type; public uint size; public LUID adapterId; public uint id; }
  [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Unicode)] public struct TARGET_DEVICE_NAME { public HEADER header; public uint flags; public uint outputTechnology; public ushort edidManufactureId; public ushort edidProductCodeId; public uint connectorInstance; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=64)] public string monitorFriendlyDeviceName; [MarshalAs(UnmanagedType.ByValTStr, SizeConst=128)] public string monitorDevicePath; }
  [StructLayout(LayoutKind.Sequential)] public struct ADVANCED_COLOR_INFO { public HEADER header; public uint value; public uint colorEncoding; public uint bitsPerColorChannel; }
  [StructLayout(LayoutKind.Sequential)] public struct SDR_WHITE_LEVEL { public HEADER header; public uint SDRWhiteLevel; }
  [StructLayout(LayoutKind.Sequential)] public struct DPI_SCALE_GET { public HEADER header; public int minScaleRel; public int curScaleRel; public int maxScaleRel; }
  [StructLayout(LayoutKind.Sequential)] public struct ADVANCED_COLOR_INFO_2 { public HEADER header; public uint value; public uint colorEncoding; public uint bitsPerColorChannel; public uint activeColorMode; }

  // Path 0: external DisplayPort monitor (target id 7). Path 1: laptop panel, INTERNAL (target id 8).
  // Path 2: virtual adapter, output technology OTHER = -1 (target id 9).
  public static int GetDisplayConfigBufferSizes(uint flags, out uint numPaths, out uint numModes) { numPaths = 3; numModes = 6; return 0; }
  public static int QueryDisplayConfig(uint flags, ref uint numPaths, PATH_INFO[] paths, ref uint numModes, MODE_INFO[] modes, IntPtr topology) {
    paths[0].targetInfo.id = 7; paths[0].sourceInfo.id = 0; paths[0].targetInfo.outputTechnology = 10;
    paths[0].targetInfo.refreshRate.Numerator = 239760; paths[0].targetInfo.refreshRate.Denominator = 1000;
    paths[1].targetInfo.id = 8; paths[1].sourceInfo.id = 1; paths[1].targetInfo.outputTechnology = 0x80000000;
    paths[1].targetInfo.refreshRate.Numerator = 60; paths[1].targetInfo.refreshRate.Denominator = 1;
    paths[2].targetInfo.id = 9; paths[2].sourceInfo.id = 2; paths[2].targetInfo.outputTechnology = 0xFFFFFFFF;
    for (int i = 0; i < 3; i++) {
      paths[i].targetInfo.adapterId.LowPart = 100 + paths[i].targetInfo.id; paths[i].sourceInfo.adapterId.LowPart = 200 + paths[i].sourceInfo.id;
    }
    return 0;
  }
  static bool HeaderOk(HEADER h, uint type, Type t, bool source) {
    if (h.type != type || h.size != (uint)Marshal.SizeOf(t) || h.adapterId.LowPart != (source ? 200u : 100u) + h.id) { return false; }
    return source ? (h.id <= 2) : (h.id >= 7 && h.id <= 9);
  }
  public static int GetTargetName(ref TARGET_DEVICE_NAME p) {
    if (!HeaderOk(p.header, 2, typeof(TARGET_DEVICE_NAME), false)) { return 31; }
    if (p.header.id == 7) { p.monitorFriendlyDeviceName = "FAKE DP MONITOR"; p.outputTechnology = 10; p.connectorInstance = 1; }
    else if (p.header.id == 9) { p.monitorFriendlyDeviceName = "FAKE VIRTUAL"; p.outputTechnology = 0xFFFFFFFF; }
    else { p.monitorFriendlyDeviceName = "FAKE PANEL"; p.outputTechnology = 0x80000000; }
    p.monitorDevicePath = "fake-path-" + p.header.id;
    return 0;
  }
  public static int GetAdvancedColor(ref ADVANCED_COLOR_INFO p) {
    if (!HeaderOk(p.header, 9, typeof(ADVANCED_COLOR_INFO), false)) { return 31; }
    if (p.header.id == 7) { p.value = 3; p.colorEncoding = 3; p.bitsPerColorChannel = 10; }
    else { p.value = 0; p.colorEncoding = 0; p.bitsPerColorChannel = 8; }
    return 0;
  }
  public static int GetAdvancedColor2(ref ADVANCED_COLOR_INFO_2 p) {
    if (!HeaderOk(p.header, 15, typeof(ADVANCED_COLOR_INFO_2), false)) { return 31; }
    return 50;
  }
  public static int GetSdrWhite(ref SDR_WHITE_LEVEL p) {
    if (!HeaderOk(p.header, 11, typeof(SDR_WHITE_LEVEL), false)) { return 31; }
    p.SDRWhiteLevel = 2500; return 0;
  }
  public static int GetDpiScale(ref DPI_SCALE_GET p) {
    if (!HeaderOk(p.header, 4294967293, typeof(DPI_SCALE_GET), true)) { return 31; }
    p.minScaleRel = -1; p.curScaleRel = 1; p.maxScaleRel = 5; return 0;
  }
}
'@
}

Describe 'display_color.ps1 (fake DC2)' {
    BeforeAll {
        Mock Add-Type {}
        Mock Get-ChildItem {}
        $out = & $displayColor | Out-String
    }

    It 'fills every device-info header correctly (no rc=31 anywhere)' {
        $out | Should -Match 'QueryDisplayConfig rc=0 paths=3'
        $out | Should -Not -Match 'rc=31'
    }

    It 'prints the monitor name and output technology' {
        $out | Should -Match "Monitor: 'FAKE DP MONITOR'  connector instance=1  output=DISPLAYPORT_EXTERNAL \(10\)"
    }

    It 'prints the INTERNAL output technology (0x80000000) instead of losing the line' {
        $out | Should -Match "Monitor: 'FAKE PANEL'  connector instance=0  output=INTERNAL \(2147483648\)"
    }

    It 'labels output technology OTHER (0xFFFFFFFF) as OTHER, not INTERNAL' {
        $out | Should -Match "Monitor: 'FAKE VIRTUAL'  connector instance=0  output=OTHER \(4294967295\)"
    }

    It 'computes the path refresh rate from the rational' {
        $out | Should -Match 'Path refresh: 239\.76 Hz'
        $out | Should -Match 'Path refresh: 60 Hz'
    }

    It 'decodes HDR flags and the wire colour encoding' {
        $out | Should -Match 'HDR supported=True  HDR enabled=True  wideColorEnforced=False  forceDisabled=False'
        $out | Should -Match ([regex]::Escape('colorEncoding=YCbCr 4:2:0 (chroma subsampled) [3]   bitsPerColorChannel=10'))
        $out | Should -Match ([regex]::Escape('colorEncoding=RGB (full 4:4:4) [0]   bitsPerColorChannel=8'))
        $out | Should -Match 'ADVANCED COLOR 2: rc=50 \(not supported on this build\)'
    }

    It 'prints the SDR white level and maps the DPI step indexes to percentages' {
        $out | Should -Match 'SDR white level: 2500'
        $out | Should -Match 'DPI SCALING: current=150%  Windows-recommended=125%'
    }

    It 'finds the colour settings of the NVIDIA driver on a Turkish system, where I is not the capital of i' {
        Mock Get-ChildItem { [pscustomobject]@{ PSChildName = '0000'; PSPath = 'made-up' } } -ParameterFilter { "$Path" -like '*{4d36e968-*' }
        Mock Get-ItemProperty { [pscustomobject]@{ DriverDesc = 'NVIDIA GPU'; EDID_A = 1; HDMI_B = 2; DitherC = 3; Fan_D = 4 } } -ParameterFilter { "$Path" -eq 'made-up' }
        $thread = [Threading.Thread]::CurrentThread
        $before = $thread.CurrentCulture
        $thread.CurrentCulture = 'tr-TR'
        try { $found = & $displayColor | Out-String } finally { $thread.CurrentCulture = $before }
        foreach ($n in 'EDID_A = 1', 'HDMI_B = 2', 'DitherC = 3') { $found | Should -Match $n }
        $found | Should -Not -Match 'Fan_D'
    }
}
