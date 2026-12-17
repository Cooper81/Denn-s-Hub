// Copyright (c) 2026 Cooper81 - MIT License
using System.Diagnostics;
using System.Security.Principal;

namespace DennsHub.Companion;

/// <summary>Tray icon + timer: collects PC data and pushes it to the hub.</summary>
sealed class TrayApp : ApplicationContext
{
    readonly NotifyIcon _tray;
    readonly System.Windows.Forms.Timer _timer = new();
    readonly Collector _collector = new();
    readonly ToolStripMenuItem _statusItem = new("Starte …") { Enabled = false };
    AppConfig _cfg = AppConfig.Load();
    HubClient? _client;
    bool _busy;
    readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(30) };
    readonly ToolStripMenuItem _updateItem = new("") { Visible = false, Font = new Font(SystemFonts.MenuFont ?? SystemFonts.DefaultFont, FontStyle.Bold) };
    UpdateInfo? _update;
    readonly System.Windows.Forms.Timer _updateTimer = new() { Interval = 24 * 3600 * 1000 };

    public static readonly Icon AppIcon = LoadIcon();

    static Icon LoadIcon()
    {
        using var s = typeof(TrayApp).Assembly.GetManifestResourceStream("logo.ico");
        return s != null ? new Icon(s) : SystemIcons.Application;
    }

    static bool IsAdmin()
    {
        using var id = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
    }

    public TrayApp()
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add(_statusItem);
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Hub im Browser öffnen", null, (_, _) => OpenHub());
        menu.Items.Add("Kacheln bearbeiten (Hub-Editor) …", null, (_, _) => ShowEditor());
        menu.Items.Add("Einstellungen …", null, (_, _) => ShowSettings());
        _updateItem.Click += async (_, _) => await InstallUpdateAsync();
        menu.Items.Add(_updateItem);
        menu.Items.Add($"Nach Updates suchen (Version {UpdateService.Current})", null, async (_, _) => await CheckForUpdatesAsync(manual: true));
        menu.Items.Add("Hub-Update (Pi) prüfen …", null, async (_, _) => await HubUpdateAsync());
        menu.Items.Add("App auf dem Pi-Display beenden", null, async (_, _) => await StopPiAppsAsync());
        if (!IsAdmin())
            menu.Items.Add("Mit Admin-Rechten neu starten (CPU-Temperatur)", null, (_, _) => RestartAsAdmin());
        menu.Items.Add(new ToolStripSeparator());
        menu.Items.Add("Beenden", null, (_, _) => ExitThread());

        _tray = new NotifyIcon { Icon = AppIcon, Text = "Denn's Hub Companion", ContextMenuStrip = menu, Visible = true };
        _tray.DoubleClick += (_, _) => ShowSettings();

        _timer.Tick += async (_, _) => await TickAsync();
        ApplyConfig();

        _http.DefaultRequestHeaders.UserAgent.ParseAdd("DennsHubCompanion/" + UpdateService.Current);
        _updateTimer.Tick += async (_, _) => await CheckForUpdatesAsync(manual: false);
        _updateTimer.Start();
        _ = StartupUpdateCheckAsync();

        if (!_cfg.IsComplete) ShowSettings();
    }

    // ---------- updates ----------

    async Task StartupUpdateCheckAsync()
    {
        await Task.Delay(TimeSpan.FromSeconds(45)); // let the app settle first
        await CheckForUpdatesAsync(manual: false);
    }

    /// <summary>Looks for a newer companion. A user who asked (manual) gets an answer; the automatic check only shows a hint.</summary>
    async Task CheckForUpdatesAsync(bool manual)
    {
        if (!manual && !_cfg.CheckUpdates) return;
        try
        {
            _update = await UpdateService.CheckAsync(_http, _cfg.UpdateRepo);
        }
        catch (Exception e)
        {
            if (manual) MessageBox.Show("Die Update-Suche ist fehlgeschlagen:\n" + e.Message, "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        if (_update == null)
        {
            _updateItem.Visible = false;
            if (manual) MessageBox.Show($"Der Companion ist aktuell (Version {UpdateService.Current}).", "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        _updateItem.Text = $"Update auf Version {_update.Version} installieren";
        _updateItem.Visible = true;
        if (manual) await InstallUpdateAsync();
        else _tray.ShowBalloonTip(10000, "Denn's Hub Companion", $"Version {_update.Version} ist verfügbar. Rechtsklick auf das Symbol → „Update installieren“.", ToolTipIcon.Info);
    }

    /// <summary>Never installs without a yes: the user sees the version and the release notes first.</summary>
    async Task InstallUpdateAsync()
    {
        if (_update == null) return;
        var notes = string.IsNullOrWhiteSpace(_update.Notes) ? "" : "\n\nÄnderungen:\n" + _update.Notes;
        var ask = MessageBox.Show($"Version {_update.Version} ist verfügbar (installiert: {UpdateService.Current}).{notes}\n\nJetzt installieren? Der Companion startet danach neu.",
            "Denn's Hub Companion – Update", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
        if (ask != DialogResult.Yes) return;
        try
        {
            SetStatus("Lade Update …");
            var stage = await UpdateService.StageAsync(_http, _update);
            UpdateService.LaunchInstaller(stage);
            ExitThread();
        }
        catch (Exception e)
        {
            SetStatus("Update fehlgeschlagen");
            MessageBox.Show("Das Update konnte nicht installiert werden. Die bisherige Version bleibt erhalten.\n\n" + e.Message,
                "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    /// <summary>Emergency exit: closes the app (e.g. IPTV) that covers the Pi dashboard.</summary>
    async Task StopPiAppsAsync()
    {
        if (_client == null) { ShowSettings(); return; }
        var err = await _client.StopAppsAsync();
        SetStatus(err == null ? "App auf dem Pi beendet" : "Fehler: " + err);
        if (err != null) MessageBox.Show("Die App konnte nicht beendet werden: " + err, "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Warning);
    }

    /// <summary>Asks the Pi whether it has a newer hub version and, after a yes, tells it to install it.</summary>
    async Task HubUpdateAsync()
    {
        if (_client == null) { ShowSettings(); return; }
        await _client.CheckHubUpdateNowAsync();
        var (available, latest, current, error) = await _client.GetUpdateAsync();
        if (error != null) { MessageBox.Show("Hub-Update-Prüfung: " + error, "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Warning); return; }
        if (!available) { MessageBox.Show($"Der Hub ist aktuell (Version {current}).", "Denn's Hub Companion", MessageBoxButtons.OK, MessageBoxIcon.Information); return; }
        var ask = MessageBox.Show($"Auf dem Hub ist Version {latest} verfügbar (installiert: {current}).\n\nJetzt installieren? Der Pi lädt das Update, prüft es und startet den Hub neu (ca. 1–2 Minuten). Bei einem Fehler wird die alte Version automatisch wiederhergestellt.",
            "Denn's Hub Companion – Hub-Update", MessageBoxButtons.YesNo, MessageBoxIcon.Question);
        if (ask != DialogResult.Yes) return;
        var err = await _client.RequestUpdateAsync();
        MessageBox.Show(err == null ? "Das Update wurde angefordert. Der Hub startet gleich neu." : "Fehler: " + err, "Denn's Hub Companion",
            MessageBoxButtons.OK, err == null ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
    }

    void ApplyConfig()
    {
        _client?.Dispose();
        _client = _cfg.IsComplete ? new HubClient(_cfg.Url, _cfg.Token) : null;
        _collector.Claude.SessionLimit = _cfg.SessionLimitMio * 1e6;
        _collector.Claude.WeekLimit = _cfg.WeekLimitMio * 1e6;
        _collector.PcValues = _cfg.PcValues;
        _timer.Interval = Math.Clamp(_cfg.IntervalSeconds, 1, 60) * 1000;
        _timer.Start();
        SetStatus(_cfg.IsComplete ? "Verbinde …" : "Nicht eingerichtet – Einstellungen öffnen");
    }

    void SetStatus(string text)
    {
        _statusItem.Text = text;
        _tray.Text = ("Denn's Hub: " + text).Length > 63 ? ("Denn's Hub: " + text)[..63] : "Denn's Hub: " + text;
    }

    async Task TickAsync()
    {
        if (_busy || _client == null) return;
        _busy = true;
        try
        {
            var data = await Task.Run(_collector.Collect);
            var err = await _client.PushAsync(data);
            SetStatus(err ?? $"Verbunden · {data.Count} Kacheln");
        }
        catch (Exception e) { SetStatus("Fehler: " + e.Message); }
        finally { _busy = false; }
    }

    void ShowSettings()
    {
        using var form = new SettingsForm(_cfg);
        if (form.ShowDialog() != DialogResult.OK) return;
        _cfg = form.Result;
        _cfg.Save();
        Autostart.Set(_cfg.Autostart);
        ApplyConfig();
    }

    void ShowEditor()
    {
        if (_client == null) { ShowSettings(); return; }
        using var form = new EditorForm(_client, _cfg);
        form.ShowDialog();
        if (form.ConfigChanged) { _cfg.Save(); _collector.PcValues = _cfg.PcValues; }
    }

    void OpenHub()
    {
        try { Process.Start(new ProcessStartInfo(_cfg.Url) { UseShellExecute = true }); } catch { }
    }

    void RestartAsAdmin()
    {
        try
        {
            Process.Start(new ProcessStartInfo(Environment.ProcessPath!, "--elevated") { Verb = "runas", UseShellExecute = true });
            ExitThread();
        }
        catch { /* user declined the UAC prompt */ }
    }

    protected override void ExitThreadCore()
    {
        _timer.Stop();
        _updateTimer.Stop();
        _http.Dispose();
        _tray.Visible = false;
        _tray.Dispose();
        _client?.Dispose();
        _collector.Dispose();
        base.ExitThreadCore();
    }
}

static class Autostart
{
    const string Key = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string Name = "DennsHubCompanion";

    public static void Set(bool on)
    {
        using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(Key, writable: true);
        if (k == null) return;
        if (on) k.SetValue(Name, $"\"{Environment.ProcessPath}\"");
        else k.DeleteValue(Name, throwOnMissingValue: false);
    }
}
