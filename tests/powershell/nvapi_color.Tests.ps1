# Pester 5 tests for skills/windows-display-fault-triage/scripts/nvapi_color.ps1.
# The script needs PowerShell 7 (it uses the ::Get[T]() generic-method syntax that 5.1 cannot parse),
# so these tests skip under Windows PowerShell 5.1. Add-Type is mocked and a FAKE NvApiX with the same
# nested delegate types is compiled instead: no nvapi64.dll is loaded and no driver state changes.
# The fake models the NV_COLOR_DATA buffer the script writes: version word at offset 0, command byte
# at 6 (1 GET, 2 SET, 4 GET_DEFAULT), then format, colorimetry, policy, dynamic range, bpc at 7..11.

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

  public static int AcceptSize = 12;
  public static int AcceptVer = 2;
  public static byte[] State = new byte[5];
  public static int SetCalls = 0;
  public static byte[] LastSetPayload = null;
  public static void Reset(int size, int ver, byte format, byte range, byte bpc) {
    AcceptSize = size; AcceptVer = ver; SetCalls = 0; LastSetPayload = null;
    State = new byte[] { format, 0, 1, range, bpc };
  }

  static int Init() { return 0; }
  static int Primary(out uint id) { id = 0x80061086; return 0; }
  static int ColorControl(uint displayId, IntPtr data) {
    int word = Marshal.ReadInt32(data, 0);
    int size = word & 0xFFFF; int ver = (word >> 16) & 0xFFFF;
    byte cmd = Marshal.ReadByte(data, 6);
    if (size != AcceptSize || ver != AcceptVer) { return -9; }
    if (cmd == 1 || cmd == 4) { for (int i = 0; i < 5; i++) { Marshal.WriteByte(data, 7 + i, State[i]); } return 0; }
    if (cmd == 2) {
      SetCalls++;
      LastSetPayload = new byte[5];
      for (int i = 0; i < 5; i++) { LastSetPayload[i] = Marshal.ReadByte(data, 7 + i); }
      State = (byte[])LastSetPayload.Clone();
      return 0;
    }
    return -1;
  }
  static int ErrorMessage(int status, StringBuilder msg) { msg.Append(status == 0 ? "NVAPI_OK" : "NVAPI_ERROR"); return 0; }
  static int EnumHandle(int i, out IntPtr h) { h = IntPtr.Zero; if (i == 0) { h = new IntPtr(1); return 0; } return -7; }
  static int Dvc(IntPtr h, uint outputId, ref NV_DISPLAY_DVC_INFO info) { info.currentLevel = 0; info.minLevel = 0; info.maxLevel = 63; return 0; }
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

    It 'reads and decodes the current state without writing when -FixRange is absent' {
        [NvApiX]::Reset(12, 2, 2, 1, 3)   # YUV444, LIMITED, 10 bpc
        $out = & $nvapi | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Match 'GET size=12 ver=2 -> rc=0'
        $out | Should -Match 'CURRENT: format=YUV444 colorimetry=0 policy=BEST_QUALITY\(driver default\) dynamicRange=LIMITED \(CEA 16-235\) bpc=10bpc'
        $out | Should -Match 'handle 0 \(DISPLAY1\): rc=0 currentLevel=0 min=0 max=63'
    }

    It 'probes struct versions in order until the driver accepts one' {
        [NvApiX]::Reset(16, 4, 0, 0, 2)
        $out = & $nvapi | Out-String
        $out | Should -Match 'GET size=12 ver=2 -> rc=-9'
        $out | Should -Match 'GET size=12 ver=3 -> rc=-9'
        $out | Should -Match 'GET size=16 ver=4 -> rc=0'
        $out | Should -Not -Match 'GET size=16 ver=5'
    }

    It '-FixRange writes nothing when the range is already Full' {
        [NvApiX]::Reset(12, 2, 0, 0, 2)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Match 'Dynamic range is not Limited; nothing changed\.'
    }

    It '-FixRange on Limited sets Full + RGB + policy USER once, keeping bpc' {
        [NvApiX]::Reset(12, 2, 2, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 1
        @([NvApiX]::LastSetPayload) | Should -Be @(0, 0, 0, 0, 3)
        $out | Should -Match 'AFTER rc=0: format=RGB colorimetry=0 policy=USER dynamicRange=FULL \(VESA 0-255\) bpc=10bpc'
    }

    It '-FixRange writes nothing when no struct version is accepted' {
        [NvApiX]::Reset(99, 9, 2, 1, 3)
        $out = & $nvapi -FixRange | Out-String
        [NvApiX]::SetCalls | Should -Be 0
        $out | Should -Not -Match 'CURRENT:'
    }
}
