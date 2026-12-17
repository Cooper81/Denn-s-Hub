// Copyright (c) 2026 Cooper81 - MIT License
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace DennsHub.Companion;

/// <summary>Settings in %APPDATA%\DennsHub\companion.json. The token is encrypted per Windows user (DPAPI).</summary>
public sealed class AppConfig
{
    public string Url { get; set; } = "http://DennsHub.local:8080";
    public string TokenProtected { get; set; } = "";
    public int IntervalSeconds { get; set; } = 2;
    public bool Autostart { get; set; }

    /// <summary>Look for a newer companion on GitHub (checks only, installs nothing without asking).</summary>
    public bool CheckUpdates { get; set; } = true;
    public string UpdateRepo { get; set; } = UpdateService.DefaultRepo;

    /// <summary>Claude limits in million tokens. 0 = automatic (your own highest usage).</summary>
    public double SessionLimitMio { get; set; }
    public double WeekLimitMio { get; set; }

    /// <summary>Sources of "value from the PC" tiles added in the editor (tile id on the hub -> source). They stay on this PC:
    /// the hub never tells the companion which files to read.</summary>
    public Dictionary<string, PcValueSource> PcValues { get; set; } = new();

    [JsonIgnore]
    public string Token
    {
        get
        {
            if (string.IsNullOrEmpty(TokenProtected)) return "";
            try
            {
                var raw = ProtectedData.Unprotect(Convert.FromBase64String(TokenProtected), null, DataProtectionScope.CurrentUser);
                return Encoding.UTF8.GetString(raw);
            }
            catch { return ""; }
        }
        set => TokenProtected = string.IsNullOrEmpty(value)
            ? ""
            : Convert.ToBase64String(ProtectedData.Protect(Encoding.UTF8.GetBytes(value), null, DataProtectionScope.CurrentUser));
    }

    static string PathOnDisk => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "DennsHub", "companion.json");

    public bool IsComplete => !string.IsNullOrWhiteSpace(Url) && !string.IsNullOrEmpty(Token);

    public static AppConfig Load()
    {
        try
        {
            if (File.Exists(PathOnDisk))
                return JsonSerializer.Deserialize<AppConfig>(File.ReadAllText(PathOnDisk)) ?? new AppConfig();
        }
        catch { /* broken file: start with defaults */ }
        return new AppConfig();
    }

    public void Save()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(PathOnDisk)!);
        File.WriteAllText(PathOnDisk, JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
    }
}

/// <summary>Type "disk": Arg = drive letter (used space in percent). Type "file": Arg = path, the first line is shown (a number fills the bar).</summary>
public sealed class PcValueSource
{
    public string Type { get; set; } = "disk";
    public string Arg { get; set; } = "C";
    public string Unit { get; set; } = "";
}
