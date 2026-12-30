using System;
using System.IO;
using System.Runtime.InteropServices;

internal class TestConector {
    [DllImport("kernel32.dll")]
    static extern IntPtr GetConsoleWindow();

    static int Main(string[] args) {
        if (args.Length > 0) {
            // This test executable doubles as the child's simulated wsb.exe.
            if (GetConsoleWindow() != IntPtr.Zero) return 10;
            if (args[0] == "list") return 0;
            if (args.Length < 3 || args[1] != "--id") return 11;
            if (args[0] == "start" && args.Length == 5 && args[3] == "--config"
                && args[4].Contains("<ReadOnly>true</ReadOnly>")) return 0;
            return args[0] == "connect" || args[0] == "stop" ? 0 : 12;
        }
        var folder = Path.Combine(Path.GetTempPath(), "test publicador " + Guid.NewGuid());
        Directory.CreateDirectory(Path.Combine(folder, "edge-abc"));
        try {
            var connector = new Conector(folder, System.Reflection.Assembly.GetExecutingAssembly().Location);
            var id = Guid.NewGuid().ToString();
            if (connector.Dispatch("ping - -") != "ok") return 1;
            if (connector.Dispatch("start " + id + " edge-../../") != "invalid") return 2;
            if (connector.Dispatch("start " + id + " edge-abc") != "ok") return 3;
            if (connector.Dispatch("stop " + Guid.NewGuid() + " -") != "invalid") return 4;
            if (connector.Dispatch("stop " + id + " -") != "ok") return 5;
            Console.WriteLine("Conector e processo sem console validados.");
            return 0;
        } finally { Directory.Delete(folder, true); }
    }
}
