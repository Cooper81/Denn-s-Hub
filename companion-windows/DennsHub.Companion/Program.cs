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
