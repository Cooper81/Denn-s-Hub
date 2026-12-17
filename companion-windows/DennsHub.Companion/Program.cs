// Copyright (c) 2026 Cooper81 - MIT License
using System.Runtime.InteropServices;
using System.Text.Json;

namespace DennsHub.Companion;

static class Program
{
    [DllImport("kernel32.dll")] static extern bool AttachConsole(int pid);

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Contains("--once")) return RunOnce(args).GetAwaiter().GetResult();
        if (args.Contains("--shot")) return Shot(args);
        if (args.Contains("--shot-editor")) return ShotEditor(args);
        if (args.Contains("--shot-dialog")) return ShotDialog(args);
        if (args.Contains("--selftest")) { AttachConsole(-1); return UpdateService.SelfTest(); }

        // Only one tray instance. After an admin restart the old instance may still be closing: wait a moment.
        using var mutex = new Mutex(false, "Local\\DennsHubCompanion");
        bool owned;
        try { owned = mutex.WaitOne(args.Contains("--elevated") ? 8000 : 0); }
        catch (AbandonedMutexException) { owned = true; }
        if (!owned)
        {
            MessageBox.Show(
                "Denn's Hub Companion läuft bereits.\n\nDas Symbol findest du unten rechts in der Taskleiste (evtl. hinter dem Pfeil ^). " +
                "Rechtsklick → „Beenden“, wenn du eine neue Version starten willst.",
                "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }

        ApplicationConfiguration.Initialize();
        Application.Run(new TrayApp());
        return 0;
    }

    /// <summary>Dev helper: renders the settings window (only that window) to a PNG. Usage: --shot out.png</summary>
    static int Shot(string[] args)
    {
        var i = Array.IndexOf(args, "--shot");
        var path = i + 1 < args.Length ? args[i + 1] : "settings.png";
        ApplicationConfiguration.Initialize();
        using var f = new SettingsForm(new AppConfig { Url = "http://192.168.1.30:8080" });
        f.Show();
        Application.DoEvents();
        using var bmp = new Bitmap(f.Width, f.Height);
        f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
        bmp.Save(path);
        return 0;
    }

    /// <summary>Dev helper: renders a dialog to a PNG. Usage: --shot-dialog add|install out.png</summary>
    static int ShotDialog(string[] args)
    {
        var i = Array.IndexOf(args, "--shot-dialog");
        var which = args[i + 1]; var path = args[i + 2];
        ApplicationConfiguration.Initialize();
        using Form f = which == "add"
            ? new AddTileForm(new[] { ("pc", "PC"), ("proxmox", "Proxmox"), ("apps", "Apps") })
            : new AppInstallForm(new HubClient("http://127.0.0.1:1", "x"));
        f.Show();
        Application.DoEvents();
        using var bmp = new Bitmap(f.Width, f.Height);
        f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
        bmp.Save(path);
        return 0;
    }

    /// <summary>Dev helper: renders the editor with demo data to a PNG. Usage: --shot-editor out.png</summary>
    static int ShotEditor(string[] args)
    {
        var i = Array.IndexOf(args, "--shot-editor");
        var path = i + 1 < args.Length ? args[i + 1] : "editor.png";
        ApplicationConfiguration.Initialize();
        var demo = System.Text.Json.Nodes.JsonNode.Parse("""
            {"pages":[
              {"id":"pc","title":"PC","tiles":[
                {"id":"cpu","title":"CPU","default_title":"CPU","icon":"cpu","colors":["#22d3ee","#8b5cf6"],"warn":75,"crit":90,"hidden":false,"custom":false,"kind":null,"has_threshold":true},
                {"id":"ram","title":"Arbeitsspeicher","default_title":"RAM","icon":"ram","colors":["#8b5cf6","#ec4899"],"warn":75,"crit":90,"hidden":false,"custom":false,"kind":null,"has_threshold":true},
                {"id":"c1","title":"Laufwerk D","default_title":"Laufwerk D","icon":"board","colors":["#22d3ee","#8b5cf6"],"warn":101,"crit":101,"hidden":false,"custom":true,"kind":"pc_value","has_threshold":true},
                {"id":"gpu","title":"GPU","default_title":"GPU","icon":"gpu","colors":["#22d3ee","#ec4899"],"warn":75,"crit":90,"hidden":true,"custom":false,"kind":null,"has_threshold":true}]},
              {"id":"proxmox","title":"Proxmox","tiles":[
                {"id":"pve_cpu","title":"Proxmox CPU","default_title":"Proxmox CPU","icon":"cpu","colors":["#22d3ee","#8b5cf6"],"warn":75,"crit":90,"hidden":false,"custom":false,"kind":null,"has_threshold":true},
                {"id":"c2","title":"Home Assistant VM","default_title":"Home Assistant VM","icon":"guests","colors":["#22d3ee","#8b5cf6"],"warn":101,"crit":101,"hidden":false,"custom":true,"kind":"pve_guest","has_threshold":true}]}]}
            """);
        string? Arg(string name) { var j = Array.IndexOf(args, name); return j >= 0 && j + 1 < args.Length ? args[j + 1] : null; }
        var url = Arg("--url"); var token = Arg("--token");
        using var hub = url != null && token != null ? new HubClient(url, token) : null;
        using var f = new EditorForm(hub, new AppConfig(), hub == null ? demo : null);
        f.Show();
        if (hub != null)  // live: give the form time to load tiles and the preview, then capture both
        {
            var end = DateTime.UtcNow.AddSeconds(8);
            while (DateTime.UtcNow < end) { Application.DoEvents(); Thread.Sleep(30); }
        }
        else Application.DoEvents();
        using var bmp = new Bitmap(f.Width, f.Height);
        f.DrawToBitmap(bmp, new Rectangle(0, 0, f.Width, f.Height));
        if (hub != null)
        {
            var cap = f.CapturePreviewAsync();
            while (!cap.IsCompleted) { Application.DoEvents(); Thread.Sleep(20); }
            var (png, bounds) = cap.Result;
            if (png != null)
            {
                using var shot = Image.FromStream(new MemoryStream(png));
                using var g = Graphics.FromImage(bmp);
                var scr = f.PointToScreen(Point.Empty);
                g.DrawImage(shot, new Rectangle(bounds.X + scr.X - f.Left, bounds.Y + scr.Y - f.Top, bounds.Width, bounds.Height));
            }
        }
        bmp.Save(path);
        return 0;
    }

    /// <summary>Headless check: collect sensors twice, print the payloads, optionally push to a hub.
    /// Usage: DennsHubCompanion.exe --once [--url http://host:8080 --token XYZ]</summary>
    static async Task<int> RunOnce(string[] args)
    {
        AttachConsole(-1);
        string? Arg(string name) { var i = Array.IndexOf(args, name); return i >= 0 && i + 1 < args.Length ? args[i + 1] : null; }

        using var collector = new Collector();
        collector.Collect();
        await Task.Delay(1000);
        var data = collector.Collect();

        var opts = new JsonSerializerOptions { WriteIndented = true, PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
        Console.WriteLine(JsonSerializer.Serialize(data, opts));
        Console.WriteLine($"Temperaturen verfügbar: {collector.HasTemperatures}");

        var url = Arg("--url");
        var token = Arg("--token");
        if (url == null) return 0;
        if (token == null) { Console.WriteLine("Fehler: --token fehlt"); return 2; }

        using var hub = new HubClient(url, token);
        var err = await hub.CheckAsync() ?? await hub.PushAsync(data);
        Console.WriteLine(err == null ? $"Gesendet: {data.Count} Kacheln an {url}" : $"Fehler: {err}");
        return err == null ? 0 : 1;
    }
}
