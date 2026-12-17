// Copyright (c) 2026 Cooper81 - MIT License
using System.Drawing.Drawing2D;
using System.Text.Json.Nodes;

namespace DennsHub.Companion;

/// <summary>Hub editor: rename tiles, change colours and thresholds, hide them, add new ones, restart the hub or the Pi.</summary>
sealed class EditorForm : Form
{
    readonly HubClient? _hub;
    readonly AppConfig _cfg;
    readonly ListView _list = new() { View = View.Details, FullRowSelect = true, HideSelection = false, MultiSelect = false, BorderStyle = BorderStyle.None, HeaderStyle = ColumnHeaderStyle.None };
    readonly TextBox _title = new();
    readonly Button _c1 = new(), _c2 = new();
    readonly NumericUpDown _warn = new() { Minimum = 0, Maximum = 1000, DecimalPlaces = 0 }, _crit = new() { Minimum = 0, Maximum = 1000, DecimalPlaces = 0 };
    readonly CheckBox _hidden = new() { Text = "Auf dem Display ausblenden", AutoSize = true };
    readonly Label _info = new() { AutoSize = true, ForeColor = Theme.Muted }, _status = new() { AutoSize = true, ForeColor = Theme.Muted };
    readonly Panel _preview = new() { Height = 44 };
    Button _apply = new(), _reset = new(), _remove = new();
    JsonNode? _view;
    JsonObject? _cur;
    Color _col1 = Theme.Cyan, _col2 = Theme.Violet;

    public bool ConfigChanged { get; private set; }

    int W(int px) => Theme.W(this, px);

    public EditorForm(HubClient? hub, AppConfig cfg, JsonNode? demo = null)
    {
        _hub = hub; _cfg = cfg; _view = demo;
        Text = "Denn's Hub – Kacheln bearbeiten";
        Icon = TrayApp.AppIcon;
        BackColor = Theme.Bg; ForeColor = Theme.Text; Font = new Font("Segoe UI", 10);
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(W(860), W(560)); Size = new Size(W(940), W(620));

        // top bar
        var top = new FlowLayoutPanel { Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(W(12), W(10), W(12), W(4)), WrapContents = true };
        var add = Theme.MakeButton(this, "Neue Kachel …", Theme.Cyan, 140);
        var reload = Theme.MakeButton(this, "Neu laden", Theme.Surface, 100);
        var restart = Theme.MakeButton(this, "Hub neu starten", Theme.Surface, 150);
        var reboot = Theme.MakeButton(this, "Pi neu starten", Theme.Surface, 130);
        var off = Theme.MakeButton(this, "Pi ausschalten", Theme.Pink, 130);
        add.Click += async (_, _) => await AddAsync();
        reload.Click += async (_, _) => await LoadAsync(_cur?["id"]?.GetValue<string>());
        restart.Click += async (_, _) => await SystemAsync("restart-hub", "Den Hub-Dienst auf dem Pi neu starten? Das Display ist dabei kurz ohne Daten (ca. 10 Sekunden).");
        reboot.Click += async (_, _) => await SystemAsync("reboot", "Den Raspberry Pi neu starten? Das dauert etwa eine Minute.");
        off.Click += async (_, _) => await SystemAsync("poweroff", "Den Raspberry Pi ausschalten?\n\nDanach startet er erst wieder, wenn du ihn vom Strom trennst und neu ansteckst (oder den Strom schaltest).");
        top.Controls.AddRange(new Control[] { add, reload, restart, reboot, off });

        // status bar
        var bottom = new Panel { Dock = DockStyle.Bottom, Height = W(32), Padding = new Padding(W(14), W(6), 0, 0) };
        bottom.Controls.Add(_status);

        // list (left)
        _list.BackColor = Theme.Surface; _list.ForeColor = Theme.Text; _list.Dock = DockStyle.Fill; _list.ShowGroups = true;
        _list.Columns.Add("Kachel", W(260)); _list.Columns.Add("Zustand", W(110));
        _list.SelectedIndexChanged += (_, _) => ShowSelected();
        var left = new Panel { Dock = DockStyle.Left, Width = W(420), Padding = new Padding(W(12), W(6), W(6), W(6)) };
        left.Controls.Add(_list);

        // form (right)
        var right = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoScroll = true, Padding = new Padding(W(10), W(6), W(12), W(6)) };
        Theme.StyleInput(_title); _title.Width = W(340); _title.MaxLength = 40;
        right.Controls.Add(Theme.Caption(this, "Titel")); right.Controls.Add(_title);

        right.Controls.Add(Theme.Caption(this, "Farben (Verlauf)"));
        var colors = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false };
        foreach (var b in new[] { _c1, _c2 })
        {
            b.FlatStyle = FlatStyle.Flat; b.Width = W(100); b.Height = W(30); b.Cursor = Cursors.Hand; b.Margin = new Padding(0, 0, W(8), 0);
            b.FlatAppearance.BorderColor = Theme.Muted; colors.Controls.Add(b);
        }
        _c1.Click += (_, _) => PickColor(true); _c2.Click += (_, _) => PickColor(false);
        right.Controls.Add(colors);
        _preview.Width = W(208); _preview.Margin = new Padding(0, W(6), 0, 0);
        _preview.Paint += (_, e) =>
        {
            using var br = new LinearGradientBrush(_preview.ClientRectangle, _col1, _col2, 0f);
            e.Graphics.FillRectangle(br, _preview.ClientRectangle);
            TextRenderer.DrawText(e.Graphics, _title.Text, new Font("Segoe UI", 10, FontStyle.Bold), _preview.ClientRectangle, Color.White, TextFormatFlags.VerticalCenter | TextFormatFlags.HorizontalCenter);
        };
        _title.TextChanged += (_, _) => _preview.Invalidate();
        right.Controls.Add(_preview);

        var thr = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Margin = new Padding(0, W(10), 0, 0) };
        Theme.StyleInput(_warn); Theme.StyleInput(_crit); _warn.Width = _crit.Width = W(70);
        thr.Controls.Add(new Label { Text = "Warnung ab", AutoSize = true, ForeColor = Theme.Muted, Margin = new Padding(0, W(6), W(6), 0) });
        thr.Controls.Add(_warn);
        thr.Controls.Add(new Label { Text = "Kritisch ab", AutoSize = true, ForeColor = Theme.Muted, Margin = new Padding(W(14), W(6), W(6), 0) });
        thr.Controls.Add(_crit);
        thr.Controls.Add(new Label { Text = "%", AutoSize = true, ForeColor = Theme.Muted, Margin = new Padding(W(4), W(6), 0, 0) });
        right.Controls.Add(thr);

        _hidden.Margin = new Padding(0, W(12), 0, 0); _hidden.ForeColor = Theme.Text;
        right.Controls.Add(_hidden);
        _info.MaximumSize = new Size(W(340), 0); _info.Margin = new Padding(0, W(8), 0, W(8));
        right.Controls.Add(_info);

        var btns = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = true, MaximumSize = new Size(W(380), 0) };
        _apply = Theme.MakeButton(this, "Übernehmen", Theme.Violet, 120);
        _reset = Theme.MakeButton(this, "Standard", Theme.Surface, 100);
        _remove = Theme.MakeButton(this, "Entfernen", Theme.Err, 100);
        _apply.Click += async (_, _) => await ApplyAsync();
        _reset.Click += async (_, _) => await ResetAsync();
        _remove.Click += async (_, _) => await RemoveAsync();
        btns.Controls.AddRange(new Control[] { _apply, _reset, _remove });
        right.Controls.Add(btns);

        Controls.Add(right); Controls.Add(left); Controls.Add(bottom); Controls.Add(top);
        SetEnabled(false);
        Shown += async (_, _) => { if (_view == null) await LoadAsync(null); else Populate(null); };
    }

    void Say(string text, bool error = false) { _status.Text = text; _status.ForeColor = error ? Theme.Err : Theme.Muted; }

    async Task LoadAsync(string? keep)
    {
        if (_hub == null) return;
        Say("Lade vom Hub …");
        var (body, err) = await _hub.GetTileConfigAsync();
        if (err != null || body == null) { Say("Fehler: " + (err ?? "keine Antwort"), true); return; }
        _view = body;
        Populate(keep);
        Say(body["sources"]?["proxmox"]?.GetValue<bool>() == true || body["sources"]?["homeassistant"]?.GetValue<bool>() == true
            ? "Bereit." : "Bereit. Hinweis: Proxmox/Home Assistant sind in /etc/dennshub/config.yaml noch nicht aktiv.");
    }

    void Populate(string? keep)
    {
        _list.BeginUpdate();
        _list.Items.Clear(); _list.Groups.Clear();
        foreach (var page in _view?["pages"]?.AsArray() ?? new JsonArray())
        {
            var group = new ListViewGroup(page!["title"]!.GetValue<string>());
            _list.Groups.Add(group);
            foreach (var t in page["tiles"]!.AsArray())
            {
                var o = t!.AsObject();
                var state = o["hidden"]!.GetValue<bool>() ? "ausgeblendet" : o["custom"]!.GetValue<bool>() ? "eigene" : "";
                var item = new ListViewItem(new[] { o["title"]!.GetValue<string>(), state }, group) { Tag = o };
                if (o["hidden"]!.GetValue<bool>()) item.ForeColor = Theme.Muted;
                _list.Items.Add(item);
            }
        }
        _list.EndUpdate();
        var sel = _list.Items.Cast<ListViewItem>().FirstOrDefault(i => keep != null && ((JsonObject)i.Tag!)["id"]!.GetValue<string>() == keep)
                  ?? _list.Items.Cast<ListViewItem>().FirstOrDefault();
        if (sel != null) { sel.Selected = true; sel.EnsureVisible(); } else ShowSelected();
    }

    void SetEnabled(bool on)
    {
        foreach (Control c in new Control[] { _title, _c1, _c2, _warn, _crit, _hidden, _apply, _reset, _remove }) c.Enabled = on;
    }

    void ShowSelected()
    {
        _cur = _list.SelectedItems.Count > 0 ? (JsonObject?)_list.SelectedItems[0].Tag : null;
        SetEnabled(_cur != null);
        if (_cur == null) return;
        _title.Text = _cur["title"]!.GetValue<string>();
        var cols = _cur["colors"]!.AsArray();
        _col1 = Theme.FromHex(cols[0]!.GetValue<string>(), Theme.Cyan); _col2 = Theme.FromHex(cols[1]!.GetValue<string>(), Theme.Violet);
        ShowColors();
        var th = _cur["has_threshold"]!.GetValue<bool>();
        _warn.Enabled = _crit.Enabled = th;
        _warn.Value = Math.Clamp((decimal)_cur["warn"]!.GetValue<double>(), 0, 1000);
        _crit.Value = Math.Clamp((decimal)_cur["crit"]!.GetValue<double>(), 0, 1000);
        _hidden.Checked = _cur["hidden"]!.GetValue<bool>();
        var custom = _cur["custom"]!.GetValue<bool>();
        _remove.Enabled = custom;
        var def = _cur["default_title"]!.GetValue<string>();
        var kind = _cur["kind"]?.GetValue<string>();
        var id = _cur["id"]!.GetValue<string>();
        _info.Text = custom
            ? kind == "pc_value" && _cfg.PcValues.TryGetValue(id, out var src)
                ? $"Eigene Kachel – Quelle auf diesem PC: {(src.Type == "disk" ? "Laufwerk " + src.Arg + ":" : src.Arg)}"
                : "Eigene Kachel. Entfernen löscht sie vom Hub."
            : $"Eingebaute Kachel „{def}“ – lässt sich ausblenden, aber nicht löschen.";
        if (!th) _info.Text += "\nDiese Kachel hat keine Warnschwellen.";
        _preview.Invalidate();
    }

    void ShowColors()
    {
        _c1.BackColor = _col1; _c2.BackColor = _col2;
        _c1.Text = Theme.Hex(_col1); _c2.Text = Theme.Hex(_col2);
        _c1.ForeColor = _col1.GetBrightness() > 0.55 ? Color.Black : Color.White;
        _c2.ForeColor = _col2.GetBrightness() > 0.55 ? Color.Black : Color.White;
        _preview.Invalidate();
    }

    void PickColor(bool first)
    {
        using var dlg = new ColorDialog { Color = first ? _col1 : _col2, FullOpen = true };
        if (dlg.ShowDialog(this) != DialogResult.OK) return;
        if (first) _col1 = dlg.Color; else _col2 = dlg.Color;
        ShowColors();
    }

    async Task ApplyAsync()
    {
        if (_hub == null || _cur == null) return;
        var ch = new JsonObject();
        var title = _title.Text.Trim();
        if (title.Length is < 1 or > 40) { Say("Der Titel braucht 1 bis 40 Zeichen.", true); return; }
        if (title != _cur["title"]!.GetValue<string>()) ch["title"] = title;
        var cols = _cur["colors"]!.AsArray();
        if (Theme.Hex(_col1) != cols[0]!.GetValue<string>().ToLowerInvariant() || Theme.Hex(_col2) != cols[1]!.GetValue<string>().ToLowerInvariant())
            ch["colors"] = new JsonArray(Theme.Hex(_col1), Theme.Hex(_col2));
        if (_warn.Enabled)
        {
            if ((double)_warn.Value != _cur["warn"]!.GetValue<double>()) ch["warn"] = (double)_warn.Value;
            if ((double)_crit.Value != _cur["crit"]!.GetValue<double>()) ch["crit"] = (double)_crit.Value;
            if (_warn.Value > _crit.Value) { Say("„Warnung ab“ sollte kleiner sein als „Kritisch ab“.", true); return; }
        }
        if (_hidden.Checked != _cur["hidden"]!.GetValue<bool>()) ch["hidden"] = _hidden.Checked;
        if (ch.Count == 0) { Say("Nichts geändert."); return; }
        var id = _cur["id"]!.GetValue<string>();
        var err = await _hub.ChangeTileAsync(id, ch);
        if (err != null) { Say("Fehler: " + err, true); return; }
        await LoadAsync(id);
        Say("Gespeichert – das Display ist schon aktuell.");
    }

    async Task ResetAsync()
    {
        if (_hub == null || _cur == null) return;
        var id = _cur["id"]!.GetValue<string>();
        var err = await _hub.ChangeTileAsync(id, new JsonObject { ["title"] = null, ["colors"] = null, ["warn"] = null, ["crit"] = null, ["icon"] = null, ["hidden"] = false });
        if (err != null) { Say("Fehler: " + err, true); return; }
        await LoadAsync(id);
        Say("Auf Standard zurückgesetzt.");
    }

    async Task RemoveAsync()
    {
        if (_hub == null || _cur == null || !_cur["custom"]!.GetValue<bool>()) return;
        var id = _cur["id"]!.GetValue<string>();
        if (MessageBox.Show(this, $"Die Kachel „{_cur["title"]}“ vom Hub entfernen?", "Kachel entfernen", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        var err = await _hub.DeleteTileAsync(id);
        if (err != null) { Say("Fehler: " + err, true); return; }
        if (_cfg.PcValues.Remove(id)) ConfigChanged = true;
        await LoadAsync(null);
        Say("Kachel entfernt.");
    }

    async Task AddAsync()
    {
        if (_hub == null || _view == null) return;
        var pages = _view["pages"]!.AsArray().Select(p => (p!["id"]!.GetValue<string>(), p["title"]!.GetValue<string>()));
        using var dlg = new AddTileForm(pages);
        if (dlg.ShowDialog(this) != DialogResult.OK || dlg.Spec == null) return;
        var (body, err) = await _hub.AddTileAsync(dlg.Spec);
        if (err != null || body == null) { Say("Fehler: " + (err ?? "keine Antwort"), true); return; }
        var id = body["id"]!.GetValue<string>();
        if (dlg.PcSource != null) { _cfg.PcValues[id] = dlg.PcSource; ConfigChanged = true; }
        await LoadAsync(id);
        Say(dlg.PcSource != null ? "Kachel angelegt – der Wert kommt in wenigen Sekunden von diesem PC." : "Kachel angelegt – der Wert erscheint nach der nächsten Abfrage.");
    }

    async Task SystemAsync(string action, string question)
    {
        if (_hub == null) return;
        if (MessageBox.Show(this, question, "Denn's Hub", MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return;
        var err = await _hub.SystemAsync(action);
        Say(err == null ? "Angefordert – der Pi führt es in wenigen Sekunden aus." : "Fehler: " + err, err != null);
    }
}
