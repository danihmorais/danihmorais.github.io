using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.WebSockets;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Text;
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

    [DataContract]
    class Tab {
        [DataMember(Name="type")] public string Type { get; set; }
        [DataMember(Name="url")] public string Url { get; set; }
    }

    // Check only page metadata on loopback. Never send the tab list or query strings to the API.
    internal static string AuthenticatedArea(Stream payload) {
        var serializer = new DataContractJsonSerializer(typeof(Tab[]));
        var tabs = serializer.ReadObject(payload) as Tab[];
        if (tabs == null) return null;
        foreach (var tab in tabs) {
            Uri uri;
            if (tab == null || tab.Type != "page" || !Uri.TryCreate(tab.Url, UriKind.Absolute, out uri)) continue;
            if (uri.Scheme != "https" || !uri.IsDefaultPort || uri.UserInfo.Length != 0) continue;
            if (!uri.Host.Equals("ecrie.com.br", StringComparison.OrdinalIgnoreCase) &&
                !uri.Host.EndsWith(".ecrie.com.br", StringComparison.OrdinalIgnoreCase)) continue;
            if (uri.AbsolutePath.StartsWith("/Sistema/Autenticado/", StringComparison.OrdinalIgnoreCase))
                return "https://" + uri.Host + "/Sistema/Autenticado/";
        }
        return null;
    }

    internal static bool Confirmed(string current, ref string previous) {
        bool confirmed = current != null && current == previous;
        previous = current;
        return confirmed;
    }

    static async Task<string> WaitForLogin(ClientWebSocket backend, int port, Process edge, CancellationToken cancel) {
        var buffer = new ArraySegment<byte>(new byte[64]);
        string previous = null;
        while (!edge.HasExited) {
            var msg = await backend.ReceiveAsync(buffer, cancel);
            if (msg.MessageType != WebSocketMessageType.Text || !msg.EndOfMessage ||
                Encoding.UTF8.GetString(buffer.Array, 0, msg.Count) != "login-status")
                throw new IOException("Unexpected login request");
            var request = (HttpWebRequest)WebRequest.Create("http://127.0.0.1:" + port + "/json/list");
            request.Proxy = null;
            request.AllowAutoRedirect = false;
            request.Timeout = 4000;
            request.ReadWriteTimeout = 4000;
            string area = null;
            try {
                using (var response = request.GetResponse())
                using (var body = response.GetResponseStream()) area = AuthenticatedArea(body);
            } catch (WebException) {
                if (edge.HasExited) break;
            }
            // A redirect through an authenticated route must not start automation.
            if (Confirmed(area, ref previous)) return area;
            await SendStatus(backend, "waiting", cancel);
        }
        throw new IOException("Edge closed");
    }

    static Task SendStatus(ClientWebSocket backend, string value, CancellationToken cancel) {
        return backend.SendAsync(new ArraySegment<byte>(Encoding.UTF8.GetBytes(value)),
                                 WebSocketMessageType.Text, true, cancel);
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
                var port = UInt16.Parse(parts[0]);
                var url = new Uri("ws://127.0.0.1:" + port + parts[1]);
                backend.Options.SetRequestHeader("Authorization",
                    "Bearer " + File.ReadAllText(Path.Combine(dir, "sessao.txt")).Trim());
                await backend.ConnectAsync(target, lifetime.Token);
                lifetime.CancelAfter(TimeSpan.FromMinutes(16));
                var area = await WaitForLogin(backend, port, process, lifetime.Token);
                local.Options.Proxy = null;
                await local.ConnectAsync(url, lifetime.Token);
                await SendStatus(backend, area, lifetime.Token);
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
