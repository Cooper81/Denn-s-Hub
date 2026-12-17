// Copyright (c) 2026 Cooper81 - MIT License
namespace DennsHub.Companion;

/// <summary>Colours and small helpers shared by the dialogs (same palette as the Denn's apps).</summary>
static class Theme
{
    public static readonly Color Bg = Color.FromArgb(5, 6, 13), Surface = Color.FromArgb(19, 21, 35),
        Text = Color.FromArgb(245, 246, 253), Muted = Color.FromArgb(163, 167, 203),
        Cyan = Color.FromArgb(34, 211, 238), Violet = Color.FromArgb(139, 92, 246), Pink = Color.FromArgb(236, 72, 153),
        Ok = Color.FromArgb(69, 208, 138), Err = Color.FromArgb(255, 107, 112);

    public static int W(Control c, int px) => (int)Math.Round(px * c.DeviceDpi / 96.0);

    public static Button MakeButton(Control owner, string text, Color border, int widthPx)
    {
        var b = new Button
        {
            Text = text, FlatStyle = FlatStyle.Flat, BackColor = Surface, ForeColor = Text, Cursor = Cursors.Hand,
            Width = W(owner, widthPx), Height = W(owner, 36), Margin = new Padding(0, 0, W(owner, 8), W(owner, 4)),
        };
        b.FlatAppearance.BorderColor = border; b.FlatAppearance.BorderSize = 1;
        return b;
    }

    public static void StyleInput(Control c)
    {
        c.BackColor = Surface; c.ForeColor = Text;
        if (c is TextBox t) t.BorderStyle = BorderStyle.FixedSingle;
        if (c is ComboBox cb) { cb.FlatStyle = FlatStyle.Flat; cb.DropDownStyle = ComboBoxStyle.DropDownList; }
    }

    public static Label Caption(Control owner, string text) =>
        new() { Text = text, AutoSize = true, ForeColor = Muted, Margin = new Padding(0, W(owner, 6), 0, W(owner, 2)) };

    public static string Hex(Color c) => $"#{c.R:x2}{c.G:x2}{c.B:x2}";

    public static Color FromHex(string? hex, Color fallback)
    {
        try { return ColorTranslator.FromHtml(hex ?? ""); } catch { return fallback; }
    }
}
