// Copyright (c) 2026 Cooper81 - MIT License
using System.Text.Json.Nodes;

namespace DennsHub.Companion;

/// <summary>Dialog "Neue Kachel": Proxmox guest, Home Assistant value or a value from this PC.</summary>
sealed class AddTileForm : Form
{
    readonly ComboBox _kind = new(), _page = new(), _pcType = new();
    readonly TextBox _title = new(), _vmid = new(), _entity = new(), _min = new(), _max = new(), _pcArg = new(), _unit = new();
    readonly FlowLayoutPanel _pveBox = new(), _haBox = new(), _pcBox = new();
    readonly Label _error = new() { AutoSize = true, ForeColor = Theme.Err };

    public JsonObject? Spec { get; private set; }
    public PcValueSource? PcSource { get; private set; }

    int W(int px) => Theme.W(this, px);

    public AddTileForm(IEnumerable<(string Id, string Title)> pages)
    {
        Text = "Neue Kachel";
        Icon = TrayApp.AppIcon;
        BackColor = Theme.Bg; ForeColor = Theme.Text; Font = new Font("Segoe UI", 10);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
        StartPosition = FormStartPosition.CenterParent; AutoSize = true; AutoSizeMode = AutoSizeMode.GrowAndShrink;

        _kind.Items.AddRange(new object[] { "Proxmox VM / Container", "Home-Assistant-Wert", "Wert von diesem PC" });
        _kind.SelectedIndex = 0;
        foreach (var p in pages) _page.Items.Add(new PageItem(p.Id, p.Title));
        _page.SelectedIndex = Math.Max(0, _page.Items.Cast<PageItem>().ToList().FindIndex(p => p.Id == "proxmox"));
        _pcType.Items.AddRange(new object[] { "Laufwerk (belegt in %)", "Textdatei (erste Zeile)" });
        _pcType.SelectedIndex = 0;
        foreach (var c in new Control[] { _kind, _page, _pcType, _title, _vmid, _entity, _min, _max, _pcArg, _unit }) { Theme.StyleInput(c); c.Width = W(380); }
        _kind.SelectedIndexChanged += (_, _) => ShowKind();
        _pcType.SelectedIndexChanged += (_, _) => PcHint();

        var root = new FlowLayoutPanel
        {
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(W(20), W(14), W(20), W(14)),
        };
        Add(root, "Art der Kachel", _kind);
        Add(root, "Seite", _page);
        Add(root, "Titel auf der Kachel", _title);

        Group(_pveBox);  Add(_pveBox, "VMID (Nummer in Proxmox, z. B. 100)", _vmid);
        Group(_haBox);   Add(_haBox, "Entity-ID (z. B. sensor.wohnzimmer_temperatur)", _entity);
        Add(_haBox, "Skala für den Balken, von (optional)", _min);
        Add(_haBox, "… bis (optional)", _max);
        Group(_pcBox);   Add(_pcBox, "Quelle", _pcType);
        Add(_pcBox, "Laufwerksbuchstabe", _pcArg);
        Add(_pcBox, "Einheit (nur Textdatei mit Zahl, z. B. °C)", _unit);
        root.Controls.AddRange(new Control[] { _pveBox, _haBox, _pcBox });

        root.Controls.Add(new Label
        {
            Text = "Neue Kacheln erscheinen auf der gewählten Seite und lassen sich am Pi wie alle anderen verschieben.",
            AutoSize = true, ForeColor = Theme.Muted, Font = new Font("Segoe UI", 8.5f), MaximumSize = new Size(W(380), 0),
            Margin = new Padding(0, W(8), 0, W(4)),
        });
        _error.MaximumSize = new Size(W(380), 0); root.Controls.Add(_error);

        var buttons = new FlowLayoutPanel { AutoSize = true, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, Margin = new Padding(0, W(8), 0, 0) };
        var ok = Theme.MakeButton(this, "Hinzufügen", Theme.Violet, 120);
        var cancel = Theme.MakeButton(this, "Abbrechen", Theme.Surface, 110);
        ok.Click += (_, _) => Build();
        cancel.Click += (_, _) => DialogResult = DialogResult.Cancel;
        buttons.Controls.AddRange(new Control[] { ok, cancel });
        root.Controls.Add(buttons);
        Controls.Add(root);
        AcceptButton = ok; CancelButton = cancel;
        ShowKind();
    }

    sealed record PageItem(string Id, string Title) { public override string ToString() => Title; }

    void Group(FlowLayoutPanel p) { p.FlowDirection = FlowDirection.TopDown; p.WrapContents = false; p.AutoSize = true; p.Margin = new Padding(0); }

    void Add(Control parent, string caption, Control box)
    {
        parent.Controls.Add(Theme.Caption(this, caption));
        box.Margin = new Padding(0, 0, 0, W(2));
        parent.Controls.Add(box);
    }

    void ShowKind()
    {
        _pveBox.Visible = _kind.SelectedIndex == 0;
        _haBox.Visible = _kind.SelectedIndex == 1;
        _pcBox.Visible = _kind.SelectedIndex == 2;
        var want = _kind.SelectedIndex == 2 ? "pc" : "proxmox";
        var i = _page.Items.Cast<PageItem>().ToList().FindIndex(p => p.Id == want);
        if (i >= 0) _page.SelectedIndex = i;
        PcHint();
    }

    void PcHint() { if (_pcArg.Text is "" or "D" or "C") _pcArg.Text = _pcType.SelectedIndex == 0 ? "D" : ""; }

    void Fail(string text) { _error.Text = text; }

    void Build()
    {
        var title = _title.Text.Trim();
        if (title.Length is < 1 or > 40) { Fail("Bitte einen Titel mit 1 bis 40 Zeichen eintragen."); return; }
        var page = ((PageItem)_page.SelectedItem!).Id;
        var spec = new JsonObject { ["page"] = page, ["title"] = title };
        switch (_kind.SelectedIndex)
        {
            case 0:
                if (!int.TryParse(_vmid.Text.Trim(), out var vmid) || vmid < 100) { Fail("Die VMID ist eine Zahl ab 100 (steht in Proxmox vor dem Namen)."); return; }
                spec["kind"] = "pve_guest"; spec["vmid"] = vmid;
                break;
            case 1:
                var ent = _entity.Text.Trim().ToLowerInvariant();
                if (!System.Text.RegularExpressions.Regex.IsMatch(ent, @"^[a-z_]+\.[a-z0-9_]+$")) { Fail("Entity-ID wie sensor.wohnzimmer_temperatur."); return; }
                spec["kind"] = "ha"; spec["entity"] = ent;
                if (_min.Text.Trim() != "" || _max.Text.Trim() != "")
                {
                    if (!double.TryParse(_min.Text.Trim().Replace(',', '.'), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var lo)
                        || !double.TryParse(_max.Text.Trim().Replace(',', '.'), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var hi) || hi <= lo)
                    { Fail("Skala: beide Zahlen eintragen, „bis“ muss größer sein."); return; }
                    spec["min"] = lo; spec["max"] = hi;
                }
                break;
            default:
                var arg = _pcArg.Text.Trim();
                var isDisk = _pcType.SelectedIndex == 0;
                if (isDisk ? !System.Text.RegularExpressions.Regex.IsMatch(arg, @"^[A-Za-z]:?\\?$") : !File.Exists(arg))
                { Fail(isDisk ? "Bitte einen Laufwerksbuchstaben eintragen, z. B. D." : "Die Datei wurde nicht gefunden."); return; }
                spec["kind"] = "pc_value";
                PcSource = new PcValueSource { Type = isDisk ? "disk" : "file", Arg = isDisk ? arg[..1].ToUpperInvariant() : arg, Unit = _unit.Text.Trim() };
                break;
        }
        Spec = spec;
        DialogResult = DialogResult.OK;
    }
}
