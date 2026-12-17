// Copyright (c) 2026 Cooper81 - MIT License
namespace DennsHub.Companion;

/// <summary>Settings dialog in the Denn's colours. Uses auto-sizing layout panels so it also fits at 125 %/150 % display scaling.</summary>
sealed class SettingsForm : Form
{
    static readonly Color Bg = Color.FromArgb(5, 6, 13), Surface = Color.FromArgb(19, 21, 35),
        Text_ = Color.FromArgb(245, 246, 253), Muted = Color.FromArgb(163, 167, 203),
        Cyan = Color.FromArgb(34, 211, 238), Violet = Color.FromArgb(139, 92, 246),
        Ok = Color.FromArgb(69, 208, 138), Err = Color.FromArgb(255, 107, 112);

    readonly TextBox _url = new(), _token = new() { UseSystemPasswordChar = true };
    readonly NumericUpDown _interval = new() { Minimum = 1, Maximum = 60 };
    readonly NumericUpDown _sessionLimit = new() { DecimalPlaces = 1, Increment = 0.5M, Minimum = 0, Maximum = 100000 };
    readonly NumericUpDown _weekLimit = new() { DecimalPlaces = 1, Increment = 5M, Minimum = 0, Maximum = 1000000 };
    readonly CheckBox _autostart = new() { Text = "Mit Windows starten", AutoSize = true };
    readonly Label _result = new() { AutoSize = true };

    public AppConfig Result { get; private set; }

    int W(int px) => (int)Math.Round(px * DeviceDpi / 96.0);

    public SettingsForm(AppConfig cfg)
    {
        Result = cfg;
        Text = "Denn's Hub Companion – Einstellungen";
        Icon = TrayApp.AppIcon;
        BackColor = Bg; ForeColor = Text_; Font = new Font("Segoe UI", 10);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        AutoSize = true; AutoSizeMode = AutoSizeMode.GrowAndShrink;

        _url.Text = cfg.Url; _token.Text = cfg.Token; _interval.Value = Math.Clamp(cfg.IntervalSeconds, 1, 60);
        _autostart.Checked = cfg.Autostart; _autostart.ForeColor = Text_;
        _result.MaximumSize = new Size(W(440), 0);

        var root = new FlowLayoutPanel
        {
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(W(20), W(16), W(20), W(16)),
        };

        AddField(root, "Adresse des Hubs", _url, "z. B. http://DennsHub.local:8080 oder http://192.168.1.30:8080");
        AddField(root, "Kopplungs-Token", _token, "Steht nach der Installation auf dem Pi (/etc/dennshub/config.yaml)");

        var row = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Margin = new Padding(0, W(4), 0, W(8)) };
        row.Controls.Add(new Label { Text = "Sendeintervall (Sekunden)", AutoSize = true, ForeColor = Muted, Margin = new Padding(0, W(6), W(12), 0) });
        _interval.Width = W(70); StyleInput(_interval);
        row.Controls.Add(_interval);
        root.Controls.Add(row);

        _sessionLimit.Value = (decimal)Math.Clamp(cfg.SessionLimitMio, 0, 100000);
        _weekLimit.Value = (decimal)Math.Clamp(cfg.WeekLimitMio, 0, 1000000);
        AddNumber(root, "Claude Session-Limit (Mio Tokens)", _sessionLimit);
        AddNumber(root, "Claude Wochen-Limit (Mio Tokens)", _weekLimit);
        root.Controls.Add(new Label
        {
            Text = "0 = automatisch (dein bisher höchster Verbrauch). Werte sind eine Schätzung aus den lokalen Claude-Code-Logs.",
            AutoSize = true, ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
            MaximumSize = new Size(W(440), 0), Margin = new Padding(0, 0, 0, W(10)),
        });

        _autostart.Margin = new Padding(0, 0, 0, W(10));
        root.Controls.Add(_autostart);

        _result.ForeColor = Muted; _result.Margin = new Padding(0, 0, 0, W(10));
        root.Controls.Add(_result);

        var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false };
        var test = MakeButton("Verbindung testen", Cyan, 170);
        var save = MakeButton("Speichern", Violet, 110);
        var cancel = MakeButton("Abbrechen", Surface, 110);
        test.Click += async (_, _) => await TestAsync();
        save.Click += (_, _) => Save();
        cancel.Click += (_, _) => DialogResult = DialogResult.Cancel;
        buttons.Controls.AddRange(new Control[] { test, save, cancel });
        root.Controls.Add(buttons);

        Controls.Add(root);
        AcceptButton = save; CancelButton = cancel;
    }

    void AddField(Control parent, string caption, TextBox box, string hint)
    {
        parent.Controls.Add(new Label { Text = caption, AutoSize = true, ForeColor = Muted, Margin = new Padding(0, 0, 0, W(2)) });
        box.Width = W(440); box.Margin = new Padding(0, 0, 0, W(2)); StyleInput(box);
        parent.Controls.Add(box);
        parent.Controls.Add(new Label
        {
            Text = hint, AutoSize = true, ForeColor = Muted, Font = new Font("Segoe UI", 8.5f),
            MaximumSize = new Size(W(440), 0), Margin = new Padding(0, 0, 0, W(12)),
        });
    }

    void AddNumber(Control parent, string caption, NumericUpDown box)
    {
        var row = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Margin = new Padding(0, 0, 0, W(4)) };
        row.Controls.Add(new Label { Text = caption, AutoSize = true, ForeColor = Muted, Width = W(260), Margin = new Padding(0, W(6), W(12), 0) });
        box.Width = W(90); StyleInput(box);
        row.Controls.Add(box);
        parent.Controls.Add(row);
    }

    static void StyleInput(Control c)
    {
        c.BackColor = Surface; c.ForeColor = Text_;
        if (c is TextBox t) t.BorderStyle = BorderStyle.FixedSingle;
    }

    Button MakeButton(string text, Color border, int widthPx)
    {
        var b = new Button
        {
            Text = text, FlatStyle = FlatStyle.Flat, BackColor = Surface, ForeColor = Text_, Cursor = Cursors.Hand,
            Width = W(widthPx), Height = W(38), Margin = new Padding(0, 0, W(8), 0),
        };
        b.FlatAppearance.BorderColor = border; b.FlatAppearance.BorderSize = 1;
        return b;
    }

    AppConfig FromFields()
    {
        var c = new AppConfig { Url = _url.Text.Trim(), IntervalSeconds = (int)_interval.Value, Autostart = _autostart.Checked,
            SessionLimitMio = (double)_sessionLimit.Value, WeekLimitMio = (double)_weekLimit.Value };
        c.Token = _token.Text.Trim();
        return c;
    }

    async Task TestAsync()
    {
        var c = FromFields();
        if (!c.IsComplete) { Show("Bitte Adresse und Token eintragen.", Err); return; }
        Show("Teste …", Muted);
        using var hub = new HubClient(c.Url, c.Token);
        var err = await hub.CheckAsync();
        // an unknown tile id answers 404 only when the token is valid (401 = wrong token)
        err ??= await hub.PushAsync(new Dictionary<string, TilePayload> { ["__check"] = new(null, "", null, "", new()) });
        Show(err == null ? "Verbindung und Token in Ordnung." : "Fehler: " + err, err == null ? Ok : Err);
    }

    void Save()
    {
        var c = FromFields();
        if (!c.IsComplete) { Show("Bitte Adresse und Token eintragen.", Err); return; }
        Result = c;
        DialogResult = DialogResult.OK;
    }

    void Show(string text, Color color) { _result.Text = text; _result.ForeColor = color; }
}
