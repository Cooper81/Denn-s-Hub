// Copyright (c) 2026 Cooper81 - MIT License
using System.Text.Json.Nodes;

namespace DennsHub.Companion;

/// <summary>Dialog "App installieren": a web page as an app, or an arm64 program downloaded by the Pi from a URL.</summary>
sealed class AppInstallForm : Form
{
    readonly HubClient _hub;
    readonly ComboBox _kind = new();
    readonly TextBox _title = new(), _url = new(), _icon = new(), _sha = new(), _entry = new();
    readonly FlowLayoutPanel _binaryBox = new();
    readonly Label _warn = new() { AutoSize = true, ForeColor = Theme.Pink }, _msg = new() { AutoSize = true, ForeColor = Theme.Muted };
    readonly ProgressBar _bar = new() { Style = ProgressBarStyle.Continuous, Visible = false, Height = 10 };
    Button _ok = new(), _cancel = new();
    bool _busy;

    public string? AppId { get; private set; }

    int W(int px) => Theme.W(this, px);

    public AppInstallForm(HubClient hub)
    {
        _hub = hub;
        Text = "App installieren";
        Icon = TrayApp.AppIcon;
        BackColor = Theme.Bg; ForeColor = Theme.Text; Font = new Font("Segoe UI", 10);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent; AutoSize = true; AutoSizeMode = AutoSizeMode.GrowAndShrink;

        _kind.Items.AddRange(new object[] { "Web-App (Webseite als App)", "Linux-Programm für den Pi (arm64)" });
        _kind.SelectedIndex = 0;
        foreach (var c in new Control[] { _kind, _title, _url, _icon, _sha, _entry }) { Theme.StyleInput(c); c.Width = W(420); }
        _kind.SelectedIndexChanged += (_, _) => ShowKind();

        var root = new FlowLayoutPanel
        {
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(W(20), W(14), W(20), W(14)),
        };
        Add(root, "Art der App", _kind);
        Add(root, "Titel auf der Kachel", _title);
        Add(root, "Adresse (URL)", _url);
        Add(root, "Bild für die Kachel (URL, optional – sonst nimmt der Pi das Symbol der App)", _icon);
        _binaryBox.FlowDirection = FlowDirection.TopDown; _binaryBox.WrapContents = false; _binaryBox.AutoSize = true; _binaryBox.Margin = new Padding(0);
        Add(_binaryBox, "SHA-256-Prüfsumme (optional, empfohlen)", _sha);
        Add(_binaryBox, "Startdatei im Archiv (nur wenn mehrere Programme darin sind)", _entry);
        root.Controls.Add(_binaryBox);

        _warn.MaximumSize = new Size(W(420), 0); _warn.Margin = new Padding(0, W(8), 0, W(4));
        root.Controls.Add(_warn);
        _bar.Width = W(420); root.Controls.Add(_bar);
        _msg.MaximumSize = new Size(W(420), 0); _msg.Margin = new Padding(0, W(4), 0, W(4));
        root.Controls.Add(_msg);

        var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Margin = new Padding(0, W(8), 0, 0) };
        _ok = Theme.MakeButton(this, "Installieren", Theme.Violet, 130);
        _cancel = Theme.MakeButton(this, "Abbrechen", Theme.Surface, 110);
        _ok.Click += async (_, _) => await InstallAsync();
        _cancel.Click += (_, _) => DialogResult = DialogResult.Cancel;
        buttons.Controls.AddRange(new Control[] { _ok, _cancel });
        root.Controls.Add(buttons);
        Controls.Add(root);
        AcceptButton = _ok; CancelButton = _cancel;
        FormClosing += (_, e) => { if (_busy) e.Cancel = true; };  // the Pi is busy downloading: wait for the result
        ShowKind();
    }

    void Add(Control parent, string caption, Control box)
    {
        parent.Controls.Add(Theme.Caption(this, caption));
        box.Margin = new Padding(0, 0, 0, W(2));
        parent.Controls.Add(box);
    }

    bool IsWeb => _kind.SelectedIndex == 0;

    void ShowKind()
    {
        _binaryBox.Visible = !IsWeb;
        _warn.Text = IsWeb
            ? "Die Seite öffnet sich auf dem Pi im eigenen Fenster über dem Dashboard. Zum Beenden eine Ecke des Displays 3 Sekunden gedrückt halten (oder im Companion „App auf dem Pi-Display beenden“). Es wird nichts installiert; Anmeldungen bleiben für diese App gespeichert."
            : "Der Pi lädt das Programm herunter und führt es aus (ohne Admin-Rechte). Installiere nur Programme aus Quellen, denen du vertraust. Unterstützt: .tar.gz, .tar.xz, .zip oder ein einzelnes arm64-Programm (z. B. AppImage). Mit Prüfsumme ist es sicherer.";
        _warn.ForeColor = IsWeb ? Theme.Muted : Theme.Pink;
        _msg.Text = "";
    }

    void Lock(bool busy)
    {
        _busy = busy;
        foreach (var c in new Control[] { _kind, _title, _url, _icon, _sha, _entry, _ok, _cancel }) c.Enabled = !busy;
        _bar.Visible = busy && !IsWeb;
    }

    void Fail(string text) { _msg.Text = text; _msg.ForeColor = Theme.Err; }

    async Task InstallAsync()
    {
        var title = _title.Text.Trim();
        if (title.Length is < 1 or > 40) { Fail("Bitte einen Titel mit 1 bis 40 Zeichen eintragen."); return; }
        if (!Uri.TryCreate(_url.Text.Trim(), UriKind.Absolute, out var uri) || uri.Scheme is not ("http" or "https"))
        { Fail("Die Adresse muss mit http:// oder https:// beginnen."); return; }

        var what = IsWeb ? $"Die Seite {uri.Host} als App „{title}“ hinzufügen?"
            : $"Der Pi lädt ein Programm von {uri.Host} herunter, führt es aus und legt die App „{title}“ an.\n\n" +
              (string.IsNullOrWhiteSpace(_sha.Text) ? "Es ist keine Prüfsumme angegeben: der Pi kann die Echtheit der Datei nicht prüfen.\n\n" : "") +
              "Weiter?";
        if (MessageBox.Show(this, what, "App installieren", MessageBoxButtons.YesNo, IsWeb ? MessageBoxIcon.Question : MessageBoxIcon.Warning) != DialogResult.Yes) return;

        var spec = new JsonObject { ["kind"] = IsWeb ? "web" : "binary", ["title"] = title, ["url"] = _url.Text.Trim() };
        if (!string.IsNullOrWhiteSpace(_icon.Text)) spec["icon_url"] = _icon.Text.Trim();
        if (!IsWeb)
        {
            if (!string.IsNullOrWhiteSpace(_sha.Text)) spec["sha256"] = _sha.Text.Trim();
            if (!string.IsNullOrWhiteSpace(_entry.Text)) spec["entry"] = _entry.Text.Trim();
        }
        Lock(true);
        _msg.ForeColor = Theme.Muted; _msg.Text = "Sende an den Hub …";
        var (body, err) = await _hub.InstallAppAsync(spec);
        if (err != null || body == null) { Lock(false); Fail(err ?? "Keine Antwort vom Hub."); return; }
        AppId = body["id"]?.GetValue<string>();
        if (body["state"]?.GetValue<string>() == "done") { Lock(false); DialogResult = DialogResult.OK; return; }

        // a program: the Pi downloads in the background, we follow the progress
        var end = DateTime.UtcNow.AddMinutes(20);
        while (DateTime.UtcNow < end)
        {
            await Task.Delay(800);
            var (st, e2) = await _hub.GetInstallStatusAsync();
            if (e2 != null || st == null) { _msg.Text = "Warte auf den Hub …"; continue; }
            var state = st["state"]?.GetValue<string>();
            _msg.ForeColor = Theme.Muted; _msg.Text = st["message"]?.GetValue<string>() ?? "";
            if (st["percent"] is JsonNode p) _bar.Value = Math.Clamp(p.GetValue<int>(), 0, 100);
            if (state == "done") { Lock(false); DialogResult = DialogResult.OK; return; }
            if (state == "error") { Lock(false); Fail(_msg.Text); return; }
        }
        Lock(false); Fail("Das dauert zu lange. Schau in „Neu laden“, ob die App inzwischen da ist.");
    }
}
