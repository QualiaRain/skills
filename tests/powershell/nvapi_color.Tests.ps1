# Pester 5 tests for skills/windows-display-fault-triage/scripts/nvapi_color.ps1.
# The script needs PowerShell 7 (it uses the ::Get[T]() generic-method syntax that 5.1 cannot parse),
# so these tests skip under Windows PowerShell 5.1. Add-Type is mocked and a FAKE NvApiX with the same
# nested delegate types is compiled instead: no nvapi64.dll is loaded and no driver state changes.
# The fake follows NV_COLOR_DATA_V1..V5 in NVIDIA's public nvapi.h (github.com/NVIDIA/nvapi, pack 8), NOT
# whatever the script assumes. Every version starts NvU32 version @0, NvU16 size @4, NvU8 cmd @6 (1 GET,
# 2 SET, 4 GET_DEFAULT); then, with the offsets a C compiler gives those structs:
#   v1 (12 bytes) NvU8 colorFormat @7, NvU8 colorimetry @8
#   v2 (12 bytes) v1 + NvU8 dynamicRange @9
#   v3 (16 bytes) colorFormat @8, colorimetry @9, dynamicRange @10, NV_BPC (int) bpc @12
#   v4 (20 bytes) v3 + NV_COLOR_SELECTION_POLICY (int) colorSelectionPolicy @16
#   v5 (24 bytes) v4 + NV_DESKTOP_COLOR_DEPTH (int) depth @20

BeforeAll {
    $isPwsh7 = $PSVersionTable.PSVersion.Major -ge 7
    $nvapi = (Resolve-Path (Join-Path $PSScriptRoot '..\..\skills\windows-display-fault-triage\scripts\nvapi_color.ps1')).Path
    if (-not $isPwsh7) { return }
    Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class NvApiX {
  public delegate int InitializeD();
  public delegate int GetGDIPrimaryDisplayIdD(out uint displayId);
  public delegate int DispColorControlRawD(uint displayId, IntPtr data);
  public delegate int GetErrorMessageD(int status, StringBuilder msg);
  public delegate int EnumNvidiaDisplayHandleD(int thisEnum, out IntPtr handle);
  public delegate int GetDVCInfoD(IntPtr hDisplay, uint outputId, ref NV_DISPLAY_DVC_INFO info);
  public delegate int GetAssociatedNvidiaDisplayNameD(IntPtr hDisplay, StringBuilder name);
  [StructLayout(LayoutKind.Sequential)] public struct NV_DISPLAY_DVC_INFO { public uint version; public int currentLevel; public int minLevel; public int maxLevel; }

  static readonly int[] Sizes = { 0, 12, 12, 16, 20, 24 };
  public static int AcceptVer = 2;      // the one struct version this driver takes; 0 = none
  public static byte Format, Colorimetry, Range;
  public static int Bpc, Policy, Depth;
  public static int SetCalls = 0;
  public static void Reset(int ver, byte format, byte range, int bpc) {
    AcceptVer = ver; SetCalls = 0;
    Format = format; Colorimetry = 2; Range = range; Bpc = bpc; Policy = 1; Depth = 2;
  }

  static int Init() { return 0; }
  static int Primary(out uint id) { id = 0x80061086; return 0; }
  static int ColorControl(uint displayId, IntPtr data) {
    int word = Marshal.ReadInt32(data, 0);
    int size = word & 0xFFFF; int ver = (word >> 16) & 0xFFFF;
    byte cmd = Marshal.ReadByte(data, 6);
    if (ver < 1 || ver > 5 || size != Sizes[ver] || ver != AcceptVer) { return -9; }
    int o = ver >= 3 ? 8 : 7;
    if (cmd == 1 || cmd == 4) {
      Marshal.WriteByte(data, o, Format); Marshal.WriteByte(data, o + 1, Colorimetry);
      if (ver >= 2) { Marshal.WriteByte(data, o + 2, Range); }
      if (ver >= 3) { Marshal.WriteInt32(data, 12, Bpc); }
      if (ver >= 4) { Marshal.WriteInt32(data, 16, Policy); }
      if (ver >= 5) { Marshal.WriteInt32(data, 20, Depth); }
      return 0;
    }
    if (cmd == 2) {
      SetCalls++;
      Format = Marshal.ReadByte(data, o); Colorimetry = Marshal.ReadByte(data, o + 1);
      if (ver >= 2) { Range = Marshal.ReadByte(data, o + 2); }
      if (ver >= 3) { Bpc = Marshal.ReadInt32(data, 12); }
      if (ver >= 4) { Policy = Marshal.ReadInt32(data, 16); }
      if (ver >= 5) { Depth = Marshal.ReadInt32(data, 20); }
      return 0;
    }
    return -1;
  }
  static int ErrorMessage(int status, StringBuilder msg) { msg.Append(status == 0 ? "NVAPI_OK" : "NVAPI_ERROR"); return 0; }
  static int EnumHandle(int i, out IntPtr h) { h = IntPtr.Zero; if (i == 0) { h = new IntPtr(1); return 0; } return -7; }
  static int Dvc(IntPtr h, uint outputId, ref NV_DISPLAY_DVC_INFO info) { if (info.version != 0x10010) { return -9; } info.currentLevel = 0; info.minLevel = 0; info.maxLevel = 63; return 0; }
  static int DisplayName(IntPtr h, StringBuilder name) { name.Append("DISPLAY1"); return 0; }

  public static T Get<T>(uint id) where T : class {
    Delegate d = null;
    if (typeof(T) == typeof(InitializeD)) { d = new InitializeD(Init); }
    else if (typeof(T) == typeof(GetGDIPrimaryDisplayIdD)) { d = new GetGDIPrimaryDisplayIdD(Primary); }
    else if (typeof(T) == typeof(DispColorControlRawD)) { d = new DispColorControlRawD(ColorControl); }
    else if (typeof(T) == typeof(GetErrorMessageD)) { d = new GetErrorMessageD(ErrorMessage); }
    else if (typeof(T) == typeof(EnumNvidiaDisplayHandleD)) { d = new EnumNvidiaDisplayHandleD(EnumHandle); }
    else if (typeof(T) == typeof(GetDVCInfoD)) { d = new GetDVCInfoD(Dvc); }
    else if (typeof(T) == typeof(GetAssociatedNvidiaDisplayNameD)) { d = new GetAssociatedNvidiaDisplayNameD(DisplayName); }
    if (d == null) { throw new Exception("fake NvApiX: no delegate for " + typeof(T).Name); }
    return (T)(object)d;
  }
}
'@
}

Describe 'nvapi_color.ps1 (fake NvApiX)' -Skip:($PSVersionTable.PSVersion.Major -lt 7) {
    BeforeAll {
        Mock Add-Type {}
        Mock Start-Sleep {}
    }

    It 'reads and decodes the current state (struct v2) without writing when -FixRange is absent' {
        [NvApiX]::Reset(2, 2, 1, 3)   # YUV444, LIMITED; v2 has no bpc or policy field to report
        $out = & $nvapi | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Match 'GET size=12 ver=2 -> rc=0'
        $out | Should -Match 'CURRENT: format=YUV444 colorimetry=2 policy=n/a .* dynamicRange=LIMITED \(CEA 16-235\) bpc=n/a'
        $out | Should -Match 'handle 0 \(DISPLAY1\): rc=0 currentLevel=0 min=0 max=63'
    }

    It 'decodes every field of struct v<ver> at its own offset' -TestCases @(
        @{ ver = 3; policy = 'n/a .*' }, @{ ver = 4; policy = 'BEST_QUALITY\(driver default\)' }, @{ ver = 5; policy = 'BEST_QUALITY\(driver default\)' }
    ) {
        param($ver, $policy)
        [NvApiX]::Reset($ver, 1, 1, 3)   # YUV422, LIMITED, 10 bpc
        & $nvapi | Out-String | Should -Match "CURRENT: format=YUV422 colorimetry=2 policy=$policy dynamicRange=LIMITED \(CEA 16-235\) bpc=10bpc"
    }

    It 'probes struct versions in order until the driver accepts one' {
        [NvApiX]::Reset(4, 0, 0, 2)
        $out = & $nvapi | Out-String
        $out | Should -Match 'GET size=12 ver=2 -> rc=-9'
        $out | Should -Match 'GET size=16 ver=3 -> rc=-9'
        $out | Should -Match 'GET size=20 ver=4 -> rc=0'
        $out | Should -Not -Match 'GET size=24 ver=5'
    }

    It '-FixRange writes nothing when the range is already Full' {
        [NvApiX]::Reset(2, 0, 0, 2)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Match 'GET size=12 ver=2 -> rc=0'
        $out | Should -Match 'dynamicRange=FULL \(VESA 0-255\)'
        $out | Should -Match 'Dynamic range is not Limited; nothing changed\.'
    }

    It '-FixRange on Limited (struct v2) sets Full + RGB once and claims no bpc or policy write' {
        [NvApiX]::Reset(2, 2, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 1
        @([NvApiX]::Format, [NvApiX]::Colorimetry, [NvApiX]::Range) | Should -Be @(0, 0, 0)
        $out | Should -Match 'setting FULL, RGB, colorimetry 0\.'
        $out | Should -Match 'AFTER rc=0: format=RGB colorimetry=0 .*dynamicRange=FULL \(VESA 0-255\)'
    }

    It '-FixRange on Limited (struct v5) sets Full + RGB + policy USER once, keeping bpc' {
        [NvApiX]::Reset(5, 2, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 1
        # Depth 0 is NV_DESKTOP_COLOR_DEPTH_DEFAULT: "set if the current setting should be kept".
        @([NvApiX]::Format, [NvApiX]::Colorimetry, [NvApiX]::Range, [NvApiX]::Bpc, [NvApiX]::Policy, [NvApiX]::Depth) | Should -Be @(0, 0, 0, 3, 0, 0)
        $out | Should -Match 'AFTER rc=0: format=RGB colorimetry=0 policy=USER dynamicRange=FULL \(VESA 0-255\) bpc=10bpc'
    }

    It '-FixRange writes nothing on struct v1, which has no dynamic range field' {
        [NvApiX]::Reset(1, 0, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Match 'dynamicRange=n/a'
        $out | Should -Match 'Struct v1 does not report dynamic range; nothing changed\.'
    }

    It '-FixRange writes nothing when no struct version is accepted' {
        [NvApiX]::Reset(0, 2, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Not -Match 'CURRENT:'
    }
}
