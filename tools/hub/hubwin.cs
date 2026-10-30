// hubwin.exe: makes the Study Hub its own app on the taskbar instead of one more Edge window.
// Windows groups taskbar buttons by "AppUserModelID"; Edge gives its app windows Edge's. This sets our own ID (plus the
// icon, name and the command to relaunch it when pinned) on the hub's window, and the same ID on its shortcuts, so the
// window, the Start menu entry and a taskbar pin are one "Study Hub" app with the hub's icon.
//   hubwin.exe window <icon.ico> <relaunch command>     the open "Study Hub" window
//   hubwin.exe shortcut <file.lnk>                      a shortcut (Start menu / desktop)
// Built by build_hubwin.ps1 (install_autostart.ps1 runs it).
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

static class HubWin {
    const string AppId = "UniVault.StudyHub";
    static readonly Guid FmtId = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");   // System.AppUserModel.*

    [StructLayout(LayoutKind.Sequential)] struct PropertyKey { public Guid fmtid; public uint pid; }
    [StructLayout(LayoutKind.Sequential)] struct PropVariant { public ushort vt; ushort r1, r2, r3; public IntPtr p; IntPtr p2; }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        void GetCount(out uint c); void GetAt(uint i, out PropertyKey k); void GetValue(ref PropertyKey k, out PropVariant v);
        void SetValue(ref PropertyKey k, ref PropVariant v); void Commit();
    }
    [ComImport, Guid("0000010b-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPersistFile {
        void GetClassID(out Guid c); [PreserveSig] int IsDirty();
        void Load([MarshalAs(UnmanagedType.LPWStr)] string f, uint mode); void Save([MarshalAs(UnmanagedType.LPWStr)] string f, bool remember);
        void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string f); void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string f);
    }
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class ShellLink { }

    [DllImport("shell32.dll")] static extern int SHGetPropertyStoreForWindow(IntPtr h, ref Guid iid, [MarshalAs(UnmanagedType.Interface)] out IPropertyStore s);
    delegate bool EnumProc(IntPtr h, IntPtr l);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc f, IntPtr l);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);

    static void Set(IPropertyStore s, uint pid, string value) {
        var k = new PropertyKey { fmtid = FmtId, pid = pid };
        var v = new PropVariant { vt = 31, p = Marshal.StringToCoTaskMemUni(value) };   // VT_LPWSTR
        s.SetValue(ref k, ref v);
        Marshal.FreeCoTaskMem(v.p);
    }

    static int Main(string[] a) {
        if (a.Length >= 2 && a[0] == "shortcut") {
            var link = new ShellLink();
            ((IPersistFile)link).Load(a[1], 2);
            var s = (IPropertyStore)link;
            Set(s, 5, AppId);
            s.Commit();
            ((IPersistFile)link).Save(a[1], true);
            return 0;
        }
        if (a.Length >= 3 && a[0] == "window") {
            int done = 0;
            EnumWindows((h, l) => {
                var t = new StringBuilder(256);
                GetWindowText(h, t, 256);
                uint pid; GetWindowThreadProcessId(h, out pid);
                string exe = "";
                try { exe = Process.GetProcessById((int)pid).ProcessName.ToLower(); } catch { }
                if (IsWindowVisible(h) && t.ToString() == "Study Hub" && (exe == "msedge" || exe == "chrome")) {
                    var iid = typeof(IPropertyStore).GUID;
                    IPropertyStore s;
                    if (SHGetPropertyStoreForWindow(h, ref iid, out s) == 0) {
                        // the relaunch details must be set before the ID itself
                        Set(s, 2, a[2]);                // RelaunchCommand (what a taskbar pin runs)
                        Set(s, 3, a[1] + ",0");         // RelaunchIconResource
                        Set(s, 4, "Study Hub");         // RelaunchDisplayNameResource
                        Set(s, 5, AppId);
                        Marshal.ReleaseComObject(s);
                        done++;
                    }
                }
                return true;
            }, IntPtr.Zero);
            Console.WriteLine(done + " window(s)");
            return done > 0 ? 0 : 1;
        }
        Console.WriteLine("usage: hubwin.exe window <icon> <relaunch command> | shortcut <file.lnk>");
        return 2;
    }
}
