// senku.exe: opens the Study Hub (typed "senku" in Start search, the Run box or a terminal). It only starts
// tools\hub\open_hub.vbs, which starts the hub if needed and opens the app window. Built by build_senku.ps1.
using System.Diagnostics;
using System.IO;
using System.Reflection;

class Senku {
    static void Main() {
        string dir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
        string vbs = Path.Combine(dir, "open_hub.vbs");
        if (!File.Exists(vbs)) vbs = Path.Combine(HubDir.Path, "open_hub.vbs");   // the copy on the PATH (~/.local/bin)
        Process.Start(new ProcessStartInfo("wscript.exe", "\"" + vbs + "\"") { UseShellExecute = false, CreateNoWindow = true });
    }
}
