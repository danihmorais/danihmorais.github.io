using System;
using System.Diagnostics;
using System.IO;
using System.Net.WebSockets;
using System.Threading;
using System.Threading.Tasks;

class PublicadorEdge {
    static async Task Copy(ClientWebSocket from, ClientWebSocket to, CancellationToken cancel) {
        var buffer = new ArraySegment<byte>(new byte[65536]);
        while (!cancel.IsCancellationRequested) {
            var part = await from.ReceiveAsync(buffer, cancel);
            if (part.MessageType == WebSocketMessageType.Close) return;
            await to.SendAsync(new ArraySegment<byte>(buffer.Array, 0, part.Count),
                part.MessageType, part.EndOfMessage, cancel);
        }
    }

    static async Task Run() {
        System.Net.ServicePointManager.SecurityProtocol = System.Net.SecurityProtocolType.Tls12;
        string dir = @"C:\Publicador";
        var target = new Uri(File.ReadAllText(Path.Combine(dir, "destino.txt")).Trim());
        if (target.Scheme != "wss" || !target.AbsolutePath.EndsWith("/api/sandbox/edge"))
            throw new InvalidOperationException();
        var profile = Path.Combine(Path.GetTempPath(), "Publicador-" + Guid.NewGuid().ToString("N"));
        var edge = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
                                @"Microsoft\Edge\Application\msedge.exe");
        if (!File.Exists(edge))
            edge = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                                @"Microsoft\Edge\Application\msedge.exe");
        var start = new ProcessStartInfo(edge, "--user-data-dir=\"" + profile +
            "\" --remote-debugging-address=127.0.0.1 --remote-debugging-port=0" +
            " --no-first-run --no-default-browser-check --window-size=1300,900" +
            " https://ecrie.com.br/Sistema/Default.aspx");
        start.UseShellExecute = false;
        using (var process = Process.Start(start))
        using (var local = new ClientWebSocket())
        using (var backend = new ClientWebSocket())
        using (var lifetime = new CancellationTokenSource()) {
            try {
                lifetime.CancelAfter(TimeSpan.FromSeconds(70));
                var path = Path.Combine(profile, "DevToolsActivePort");
                string[] parts = new string[0];
                while (parts.Length < 2 && !process.HasExited) {
                    await Task.Delay(250, lifetime.Token);
                    try { parts = File.ReadAllLines(path); } catch (IOException) {}
                }
                if (parts.Length < 2 || !parts[1].StartsWith("/devtools/browser/"))
                    throw new InvalidOperationException();
                var url = new Uri("ws://127.0.0.1:" + UInt16.Parse(parts[0]) + parts[1]);
                local.Options.Proxy = null;
                await local.ConnectAsync(url, lifetime.Token);
                backend.Options.SetRequestHeader("Authorization",
                    "Bearer " + File.ReadAllText(Path.Combine(dir, "sessao.txt")).Trim());
                await backend.ConnectAsync(target, lifetime.Token);
                lifetime.CancelAfter(Timeout.Infinite);
                var first = await Task.WhenAny(Copy(local, backend, lifetime.Token),
                    Copy(backend, local, lifetime.Token));
                await first;
            } finally {
                lifetime.Cancel();
                if (!process.HasExited) process.CloseMainWindow();
            }
        }
    }

    static int Main() {
        Console.WriteLine("Publicador de Editais - Edge exclusivo da Area Restrita.");
        try { Run().GetAwaiter().GetResult(); return 0; }
        catch (Exception ex) {
            Console.Error.WriteLine("Falha ao conectar o Edge do Publicador: " + ex.GetType().Name);
            return 1;
        }
    }
}
