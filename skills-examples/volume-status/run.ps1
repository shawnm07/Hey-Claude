# Hey Claude skill: report the current default output device and its own volume (read live, never remembered).
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
namespace HcVol {
    [StructLayout(LayoutKind.Sequential)] struct PROPERTYKEY { public Guid fmtid; public int pid; }
    [StructLayout(LayoutKind.Explicit, Size = 24)] struct PROPVARIANT { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr ptr; }
    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDeviceEnumerator { void EnumAudioEndpoints(int f, int s, out IntPtr c); void GetDefaultAudioEndpoint(int f, int r, out IMMDevice d); }
    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMMDevice {
        void Activate(ref Guid iid, int ctx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object o);
        void OpenPropertyStore(int access, out IPropertyStore store);
    }
    [ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore { void GetCount(out int c); void GetAt(int i, out PROPERTYKEY k); void GetValue(ref PROPERTYKEY k, out PROPVARIANT v); }
    [ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IAEV { int a(); int b(); int c(); int d(); int e(); int f(); int GetScalar(out float v); int g(); int h(); int i(); int j(); int k(); int GetMute([MarshalAs(UnmanagedType.Bool)] out bool m); }
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDE {}
    public static class Out {
        [DllImport("ole32.dll")] static extern int PropVariantClear(ref PROPVARIANT pv);
        static IMMDevice Dev() { IMMDevice d; ((IMMDeviceEnumerator)new MMDE()).GetDefaultAudioEndpoint(0, 1, out d); return d; }
        public static string Name() {
            IPropertyStore s; Dev().OpenPropertyStore(0, out s);
            var key = new PROPERTYKEY { fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14 };
            PROPVARIANT pv; s.GetValue(ref key, out pv);
            string n = pv.vt == 31 ? Marshal.PtrToStringUni(pv.ptr) : ""; PropVariantClear(ref pv); return n;
        }
        static IAEV V() { Guid g = typeof(IAEV).GUID; object o; Dev().Activate(ref g, 23, IntPtr.Zero, out o); return (IAEV)o; }
        public static int Volume() { float v; V().GetScalar(out v); return (int)Math.Round(v * 100); }
        public static bool Muted() { bool m; V().GetMute(out m); return m; }
    }
}
'@
$name = [HcVol.Out]::Name()
$label = if ($name -match '^Speakers\b') { 'the speakers' } else { $name -replace '\s*\(.*$', '' }
$mute = if ([HcVol.Out]::Muted()) { ', but muted' } else { '' }
"Audio is on $label at $([HcVol.Out]::Volume()) percent$mute."
