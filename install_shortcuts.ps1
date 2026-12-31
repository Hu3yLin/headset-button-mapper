# Creates/refreshes the Start Menu and Startup shortcuts for HeadsetButtonMapper.exe.
#
# Usage:
#   powershell -NoProfile -ExecutionPolicy Bypass -File install_shortcuts.ps1 -Exe "C:\path\HeadsetButtonMapper.exe"
#   ... -WithAumid      # optional: also stamp System.AppUserModel.ID on the Start Menu shortcut
#
# Notes:
#   * The shortcut name is bilingual on purpose: the Windows Start search matches on the
#     shortcut name, so a Chinese-only name makes a search for "Headset" return only the
#     exe file result (which has no "Pin to Start" option).
#   * -WithAumid is OFF by default: a stamped AUMID changes the app identity Windows uses
#     for Start pins, which made the previously pinned tile vanish and misbehave on this
#     machine (pin/unpin visibly toggled another app's tile). A plain .lnk is what most
#     locally-installed Win32 apps use.
param(
  [string]$Exe = "C:\Users\hueylin\apps\HeadsetButtonMapper\HeadsetButtonMapper.exe",
  [string]$AppName = "耳机线控按钮映射 (Headset Button Mapper)",
  [string]$Aumid = "Hu3yLin.HeadsetButtonMapper",
  [switch]$WithAumid
)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path $Exe)) { throw "exe not found: $Exe" }
$exeDir = Split-Path -Parent $Exe

$startPrograms = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
$startupDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\Startup'
$startLnk = Join-Path $startPrograms ($AppName + '.lnk')
$startupLnk = Join-Path $startupDir 'HeadsetButtonMapperTray.lnk'

# --- drop any leftover AUMID registration from earlier installs ---
$regPath = "HKCU:\Software\Classes\AppUserModelId\$Aumid"
if ((-not $WithAumid) -and (Test-Path $regPath)) {
  Remove-Item -Path $regPath -Recurse -Force
  Write-Output "removed stale AppUserModelId registration: $regPath"
}

# --- (re)create shortcuts ---
# WScript.Shell.Save() merges into an existing .lnk and keeps its property store
# (including a previously stamped AppUserModel.ID), so delete first when we do not
# want an AUMID on the shortcut.
if (-not $WithAumid) {
  foreach ($lnk in @($startLnk, $startupLnk)) {
    if (Test-Path $lnk) { Remove-Item $lnk -Force }
  }
}
$sh = New-Object -ComObject WScript.Shell
foreach ($lnk in @($startLnk, $startupLnk)) {
  $s = $sh.CreateShortcut($lnk)
  $s.TargetPath = $Exe
  $s.WorkingDirectory = $exeDir
  $s.IconLocation = "$Exe,0"
  $s.Description = $AppName
  $s.Save()
  Write-Output "shortcut: $lnk"
}

if ($WithAumid) {
  # register the AppUserModelId (name + icon shown for the app)
  New-Item -Path $regPath -Force | Out-Null
  Set-ItemProperty -Path $regPath -Name 'DisplayName' -Value $AppName
  Set-ItemProperty -Path $regPath -Name 'IconUri' -Value $Exe
  Set-ItemProperty -Path $regPath -Name 'ShowInSettings' -Value 1 -Type DWord

  # stamp System.AppUserModel.ID on the Start Menu shortcut
  $src = @'
using System;
using System.Runtime.InteropServices;

public static class AumidStamper {
    [ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        void GetCount(out uint cProps);
        void GetAt(uint iProp, out PROPERTYKEY pkey);
        void GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
        void SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);
        void Commit();
    }

    [StructLayout(LayoutKind.Sequential, Pack = 4)]
    struct PROPERTYKEY { public Guid fmtid; public uint pid; }

    [StructLayout(LayoutKind.Sequential)]
    struct PROPVARIANT {
        public ushort vt;
        public ushort r1, r2, r3;
        public IntPtr p1;
        public IntPtr p2;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    static extern int SHGetPropertyStoreFromParsingName(
        string path, IntPtr pbc, uint flags, ref Guid riid, out IPropertyStore store);

    public static string Set(string lnkPath, string aumid) {
        Guid iid = new Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99");
        IPropertyStore store;
        int hr = SHGetPropertyStoreFromParsingName(lnkPath, IntPtr.Zero, 2 /*GPS_READWRITE*/, ref iid, out store);
        if (hr != 0) return "SHGetPropertyStore failed 0x" + hr.ToString("X8");

        var key = new PROPERTYKEY { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 }; // PKEY_AppUserModel_ID
        var pv = new PROPVARIANT { vt = 31 /*VT_LPWSTR*/, p1 = Marshal.StringToCoTaskMemUni(aumid) };
        try {
            store.SetValue(ref key, ref pv);
            store.Commit();
        } finally {
            Marshal.FreeCoTaskMem(pv.p1);
            Marshal.ReleaseComObject(store);
        }
        return "OK";
    }
}
'@
  if (-not ('AumidStamper' -as [type])) { Add-Type -TypeDefinition $src -Language CSharp }
  Write-Output ("stamp AUMID -> " + [AumidStamper]::Set($startLnk, $Aumid))
}

# --- let the Start menu rebuild its app list ---
Get-Process StartMenuExperienceHost -ErrorAction SilentlyContinue | Stop-Process -Force
Write-Output "StartMenuExperienceHost restarted (rebuilds on next Start open)"
