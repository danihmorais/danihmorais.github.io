using System;
using System.Diagnostics;
using System.IO;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

// Interactive Windows task. No shell, network listener, WSL process or console.
internal sealed class Conector {
    readonly string root, channel, wsb;
    string owned;
    Process viewer;
    static readonly Regex Id = new Regex(@"[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}");

    internal Conector(string directory, string executable) {
        root = directory;
        channel = Path.Combine(directory, "conector-v1");
        wsb = executable;
    }

    static void RequirePrivate(string directory) {
        if ((File.GetAttributes(directory) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("Reparse point");
        var acl = Directory.GetAccessControl(directory);
        var allowed = new [] { WindowsIdentity.GetCurrent().User.Value, "S-1-5-18", "S-1-5-32-544" };
        var sid = typeof(SecurityIdentifier);
        if (Array.IndexOf(allowed, acl.GetOwner(sid).Value) < 0)
            throw new UnauthorizedAccessException();
        foreach (FileSystemAccessRule rule in acl.GetAccessRules(true, true, sid))
            if (rule.AccessControlType == AccessControlType.Allow &&
                Array.IndexOf(allowed, rule.IdentityReference.Value) < 0)
                throw new UnauthorizedAccessException();
    }

    Process Launch(string args, bool capture) {
        return Process.Start(new ProcessStartInfo(wsb, args) {
            UseShellExecute = false, CreateNoWindow = true,
            WorkingDirectory = Environment.SystemDirectory, RedirectStandardOutput = capture
        });
    }

    string Run(string args, int seconds) {
        using (var process = Launch(args, true)) {
            var output = process.StandardOutput.ReadToEndAsync();
            if (!process.WaitForExit(seconds * 1000)) {
                process.Kill();
                throw new TimeoutException();
            }
            if (process.ExitCode != 0 || !output.Wait(2000)) throw new IOException();
            return output.Result.Replace("\0", "");
        }
    }

    void Stop() {
        if (owned == null) return;
        Run("stop --id " + owned, 12);
        owned = null;
        if (viewer != null) {
            if (!viewer.WaitForExit(1500)) viewer.Kill();
            viewer.Dispose();
            viewer = null;
        }
    }

    internal string Dispatch(string request) {
        if (request == "ping - -") return "ok";
        string[] fields = request.Split(' ');
        Guid parsed;
        if (fields.Length != 3 || !Guid.TryParseExact(fields[1], "D", out parsed)) return "invalid";
        string id = parsed.ToString("D");
        string phase = "invalid";
        try {
            if (fields[0] == "stop" && fields[2] == "-") {
                if (owned == null) return "ok";
                if (owned != id) return "invalid";
                phase = "stop";
                Stop();
                return "ok";
            }
            if (fields[0] != "start" || !Regex.IsMatch(fields[2], @"\Aedge-[a-z0-9_]{1,64}\z"))
                return "invalid";
            string folder = Path.Combine(root, fields[2]);
            if (!Directory.Exists(folder) || (File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0)
                return "invalid";
            phase = "list";
            if (Id.IsMatch(Run("list", 20))) return "busy";
            if (viewer != null) { viewer.Dispose(); viewer = null; }
            owned = null;
            // Build the restricted configuration here. Never run XML supplied by a request.
            string xml = "<Configuration><vGPU>Disable</vGPU><ClipboardRedirection>Disable</ClipboardRedirection>" +
                "<AudioInput>Disable</AudioInput><VideoInput>Disable</VideoInput><PrinterRedirection>Disable</PrinterRedirection>" +
                "<Networking>Enable</Networking><MappedFolders><MappedFolder><HostFolder>" + folder +
                @"</HostFolder><SandboxFolder>C:\Publicador</SandboxFolder><ReadOnly>true</ReadOnly>" +
                @"</MappedFolder></MappedFolders><LogonCommand><Command>cmd.exe /d /c C:\Publicador\iniciar.cmd" +
                "</Command></LogonCommand></Configuration>";
            phase = "start";
            owned = id;
            Run("start --id " + id + " --config \"" + xml + "\"", 45);
            phase = "connect";
            viewer = Launch("connect --id " + id, false);
            if (viewer.WaitForExit(500) && viewer.ExitCode != 0) throw new IOException();
            return "ok";
        } catch (Exception) {
            if (phase == "start" || phase == "connect") try { Stop(); } catch (Exception) {}
            return phase;
        }
    }

    void ProcessRequest(string path) {
        string nonce = Path.GetFileNameWithoutExtension(path);
        if (!Regex.IsMatch(nonce, @"\A[a-f0-9]{32}\z")) return;
        var file = new FileInfo(path);
        if ((file.Attributes & FileAttributes.ReparsePoint) != 0 || file.Length > 160 ||
            file.LastWriteTimeUtc < DateTime.UtcNow.AddSeconds(-15)) return;
        string text = File.ReadAllText(path);
        File.Delete(path);
        string reply = Dispatch(text);
        string tmp = Path.Combine(channel, nonce + ".out");
        using (var stream = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write))
        using (var writer = new StreamWriter(stream, System.Text.Encoding.ASCII))
            writer.Write(reply);
        File.Move(tmp, Path.Combine(channel, nonce + ".res"));
    }

    void Serve() {
        RequirePrivate(root);
        Directory.CreateDirectory(channel);
        RequirePrivate(channel);
        using (var lease = new FileStream(Path.Combine(channel, "ativo.lock"), FileMode.OpenOrCreate,
                                         FileAccess.Write, FileShare.None)) {
            for (;;) {
                foreach (string path in Directory.GetFiles(channel, "*.req")) {
                    try { ProcessRequest(path); } catch (IOException) {}
                }
                Thread.Sleep(350);
            }
        }
    }

    static int Main(string[] args) {
        try {
            if (args.Length != 1 || !Path.IsPathRooted(args[0]) ||
                !String.Equals(Path.GetFileName(args[0]), "wsb.exe", StringComparison.OrdinalIgnoreCase))
                return 2;
            new Conector(@"D:\PublicadorSandbox", args[0]).Serve();
            return 0;
        } catch (UnauthorizedAccessException) { return 5; }
          catch (Exception) { return 1; }
    }
}
