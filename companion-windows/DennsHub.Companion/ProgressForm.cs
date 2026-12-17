// Copyright (c) 2026 Cooper81 - MIT License
using System.Text.Json.Nodes;

namespace DennsHub.Companion;

/// <summary>Follows an installation that the Pi runs in the background (status from /api/apps/install/status).</summary>
sealed class ProgressForm : Form
{
    readonly HubClient _hub;
    readonly Label _msg = new() { AutoSize = true, ForeColor = Theme.Muted };
    readonly ProgressBar _bar = new() { Style = ProgressBarStyle.Continuous, Height = 12 };
    readonly Button _close;
    bool _running = true;

    public string? ResultMessage { get; private set; }
    public bool Succeeded { get; private set; }

    int W(int px) => Theme.W(this, px);

    public ProgressForm(HubClient hub, string title)
    {
        _hub = hub;
        Text = title;
        Icon = TrayApp.AppIcon;
        BackColor = Theme.Bg; ForeColor = Theme.Text; Font = new Font("Segoe UI", 10);
        FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false; ControlBox = false;
        StartPosition = FormStartPosition.CenterParent; AutoSize = true; AutoSizeMode = AutoSizeMode.GrowAndShrink;
        var root = new FlowLayoutPanel
        {
            FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink, Padding = new Padding(W(20), W(16), W(20), W(16)),
        };
        _msg.MaximumSize = new Size(W(420), 0); _msg.Text = "Starte …";
        _bar.Width = W(420); _bar.Margin = new Padding(0, W(8), 0, W(8));
        _close = Theme.MakeButton(this, "Schließen", Theme.Surface, 110);
        _close.Enabled = false;
        _close.Click += (_, _) => DialogResult = Succeeded ? DialogResult.OK : DialogResult.Cancel;
        root.Controls.AddRange(new Control[] { _msg, _bar, _close });
        Controls.Add(root);
        Shown += async (_, _) => await FollowAsync();
    }

    async Task FollowAsync()
    {
        var end = DateTime.UtcNow.AddMinutes(20);
        while (_running && DateTime.UtcNow < end)
        {
            await Task.Delay(800);
            var (st, err) = await _hub.GetInstallStatusAsync();
            if (err != null || st == null) { _msg.Text = "Warte auf den Hub …"; continue; }
            var state = st["state"]?.GetValue<string>();
            _msg.ForeColor = Theme.Muted; _msg.Text = st["message"]?.GetValue<string>() ?? "";
            if (st["percent"] is JsonNode p) _bar.Value = Math.Clamp(p.GetValue<int>(), 0, 100);
            if (state is "done" or "error")
            {
                Succeeded = state == "done"; ResultMessage = _msg.Text;
                _msg.ForeColor = Succeeded ? Theme.Ok : Theme.Err;
                _running = false; _close.Enabled = true;
                return;
            }
        }
        ResultMessage = "Das dauert zu lange. Schau später mit „Neu laden“ nach.";
        _msg.Text = ResultMessage; _msg.ForeColor = Theme.Err; _close.Enabled = true;
    }
}
