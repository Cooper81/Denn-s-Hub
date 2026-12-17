// Copyright (c) 2026 Cooper81 - MIT License
using System.Diagnostics;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace DennsHub.Companion;

public sealed record UpdateInfo(string Version, string Tag, string ZipName, string ZipUrl, string SumsUrl, string Notes);

/// <summary>
/// Updates the companion from GitHub Releases: finds the newest release, downloads the zip, verifies its SHA-256 against the
/// release's SHA256SUMS, unpacks safely and swaps the files after the app has exited (with automatic restore on failure).
/// Only github.com is contacted, and nothing is installed without the user's confirmation.
/// </summary>
public static class UpdateService
{
    public const string DefaultRepo = "Cooper81/Denn-s-Hub";
    const long MaxDownload = 64L * 1024 * 1024;
    static readonly Regex ZipRe = new(@"^DennsHubCompanion-(\d+\.\d+\.\d+)-win-x64\.zip$");

    public static string Current
    {
        get { var v = Assembly.GetExecutingAssembly().GetName().Version; return v == null ? "0.0.0" : $"{v.Major}.{v.Minor}.{v.Build}"; }
    }

    static string Root => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DennsHub", "update");

    // ---------- version + checksum (pure, covered by --selftest) ----------

    public static bool TryParse(string text, out Version version)
    {
        var m = Regex.Match(text.Trim(), @"^v?(\d+)\.(\d+)\.(\d+)");
        version = m.Success ? new Version(int.Parse(m.Groups[1].Value), int.Parse(m.Groups[2].Value), int.Parse(m.Groups[3].Value)) : new Version(0, 0, 0);
        return m.Success;
    }

    public static bool IsNewer(string candidate, string current) =>
        TryParse(candidate, out var a) && TryParse(current, out var b) && a > b;

    public static void VerifySha256(string path, string sums, string name)
    {
        string? want = null;
        foreach (var line in sums.Split('\n'))
        {
            var parts = line.Trim().Split(new[] { ' ', '\t' }, 2, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length == 2 && parts[1].TrimStart('*').Trim() == name) want = parts[0].ToLowerInvariant();
        }
        if (want == null) throw new InvalidDataException($"{name} fehlt in SHA256SUMS");
        using var fs = File.OpenRead(path);
        var have = Convert.ToHexString(SHA256.HashData(fs)).ToLowerInvariant();
        if (have != want) throw new InvalidDataException("Prüfsumme stimmt nicht – das Update wird NICHT installiert");
    }

    /// <summary>Unpacks without ever writing outside <paramref name="dest"/> (zip-slip protection).</summary>
    public static void SafeExtract(string zipPath, string dest)
    {
        var root = Path.GetFullPath(dest);
        Directory.CreateDirectory(root);
        using var zip = ZipFile.OpenRead(zipPath);
        foreach (var e in zip.Entries)
        {
            var target = Path.GetFullPath(Path.Combine(root, e.FullName));
            if (target != root && !target.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("Unsicherer Pfad im Archiv: " + e.FullName);
            if (e.FullName.EndsWith('/') || e.FullName.EndsWith('\\')) { Directory.CreateDirectory(target); continue; }
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            e.ExtractToFile(target, overwrite: true);
        }
    }

    static void RequireGitHub(string url)
    {
        if (!Regex.IsMatch(url, @"^https://(api\.github\.com|github\.com|objects\.githubusercontent\.com)/"))
            throw new InvalidDataException("Unerwartete Download-Adresse");
    }

    // ---------- GitHub ----------

    /// <summary>Returns the newest stable release if it is newer than this version, else null.</summary>
    public static async Task<UpdateInfo?> CheckAsync(HttpClient http, string repo, CancellationToken ct = default)
    {
        if (!Regex.IsMatch(repo, @"^[\w.-]+/[\w.-]+$")) throw new InvalidDataException("Update-Repository hat nicht die Form Besitzer/Name");
        using var resp = await http.GetAsync($"https://api.github.com/repos/{repo}/releases/latest", ct);
        if (resp.StatusCode == System.Net.HttpStatusCode.NotFound) return null; // nothing published yet
        resp.EnsureSuccessStatusCode();
        using var doc = JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
        var r = doc.RootElement;
        var tag = r.GetProperty("tag_name").GetString() ?? "";
        if (!TryParse(tag, out _) || !IsNewer(tag, Current)) return null;
        string? zipName = null, zipUrl = null, sumsUrl = null;
        foreach (var a in r.GetProperty("assets").EnumerateArray())
        {
            var name = a.GetProperty("name").GetString() ?? "";
            var url = a.GetProperty("browser_download_url").GetString() ?? "";
            if (ZipRe.IsMatch(name)) { zipName = name; zipUrl = url; }
            else if (name == "SHA256SUMS") sumsUrl = url;
        }
        if (zipName == null || zipUrl == null || sumsUrl == null) return null; // release without Windows package or checksums
        var notes = r.TryGetProperty("body", out var b) ? b.GetString() ?? "" : "";
        return new UpdateInfo(tag.TrimStart('v'), tag, zipName, zipUrl, sumsUrl, notes.Length > 600 ? notes[..600] : notes);
    }

    /// <summary>Downloads, verifies and unpacks the update. Returns the folder with the new files.</summary>
    public static async Task<string> StageAsync(HttpClient http, UpdateInfo info, CancellationToken ct = default)
    {
        RequireGitHub(info.ZipUrl); RequireGitHub(info.SumsUrl);
        if (Directory.Exists(Root)) Directory.Delete(Root, recursive: true);
        Directory.CreateDirectory(Root);
        var zipPath = Path.Combine(Root, info.ZipName);
        using (var resp = await http.GetAsync(info.ZipUrl, HttpCompletionOption.ResponseHeadersRead, ct))
        {
            resp.EnsureSuccessStatusCode();
            if (resp.Content.Headers.ContentLength > MaxDownload) throw new InvalidDataException("Download zu groß");
            await using var src = await resp.Content.ReadAsStreamAsync(ct);
            await using var dst = File.Create(zipPath);
            var buf = new byte[81920]; long total = 0; int n;
            while ((n = await src.ReadAsync(buf, ct)) > 0)
            {
                total += n;
                if (total > MaxDownload) throw new InvalidDataException("Download zu groß");
                await dst.WriteAsync(buf.AsMemory(0, n), ct);
            }
        }
        VerifySha256(zipPath, await http.GetStringAsync(info.SumsUrl, ct), info.ZipName);
        var stage = Path.Combine(Root, "stage");
        SafeExtract(zipPath, stage);
        if (!File.Exists(Path.Combine(stage, "DennsHubCompanion.exe"))) throw new InvalidDataException("Paket enthält keine DennsHubCompanion.exe");
        return stage;
    }

    /// <summary>Starts a helper that waits until this app has exited, swaps the files, restarts the app and restores the
    /// old files if copying fails. The caller must exit right after this returns.</summary>
    public static void LaunchInstaller(string stage)
    {
        var exe = Environment.ProcessPath ?? throw new InvalidOperationException("Programmpfad unbekannt");
        var install = Path.GetDirectoryName(exe)!;
        try
        {
            var probe = Path.Combine(install, ".write-test");
            File.WriteAllText(probe, "x"); File.Delete(probe);
        }
        catch { throw new IOException("Der Installationsordner ist nicht beschreibbar. Bitte das Paket von GitHub manuell entpacken."); }

        var backup = Path.Combine(Root, "backup");
        var script = Path.Combine(Root, "install-update.cmd");
        var pid = Environment.ProcessId;
        var cmd = new StringBuilder();
        cmd.AppendLine("@echo off");
        cmd.AppendLine(":wait");
        cmd.AppendLine($"tasklist /FI \"PID eq {pid}\" 2>nul | find \"{pid}\" >nul && (timeout /t 1 /nobreak >nul & goto wait)");
        cmd.AppendLine($"rmdir /s /q \"{backup}\" 2>nul");
        cmd.AppendLine($"robocopy \"{install}\" \"{backup}\" /E /R:2 /W:1 >nul");
        cmd.AppendLine($"robocopy \"{stage}\" \"{install}\" /E /R:5 /W:1 >nul");
        cmd.AppendLine($"if errorlevel 8 robocopy \"{backup}\" \"{install}\" /E /R:5 /W:1 >nul");
        cmd.AppendLine($"start \"\" \"{exe}\"");
        cmd.AppendLine($"rmdir /s /q \"{stage}\" 2>nul");
        Directory.CreateDirectory(Root);
        File.WriteAllText(script, cmd.ToString(), Encoding.ASCII);
        Process.Start(new ProcessStartInfo("cmd.exe", $"/c \"{script}\"") { CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden });
    }

    // ---------- self test: DennsHubCompanion.exe --selftest ----------

    public static int SelfTest()
    {
        int failed = 0;
        void Check(string name, bool ok) { Console.WriteLine((ok ? "PASS " : "FAIL ") + name); if (!ok) failed++; }
        bool Throws(Action a) { try { a(); return false; } catch (InvalidDataException) { return true; } }

        Check("0.10.0 > 0.9.0", IsNewer("0.10.0", "0.9.0"));
        Check("v1.0.0 > 0.99.9", IsNewer("v1.0.0", "0.99.9"));
        Check("0.6.0 is not newer than 0.6.0", !IsNewer("0.6.0", "0.6.0"));
        Check("garbage is not newer", !IsNewer("latest", "0.1.0"));

        var tmp = Path.Combine(Path.GetTempPath(), "dennshub-selftest-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(tmp);
        try
        {
            var file = Path.Combine(tmp, "x.zip");
            File.WriteAllBytes(file, new byte[] { 1, 2, 3 });
            var good = Convert.ToHexString(SHA256.HashData(new byte[] { 1, 2, 3 })).ToLowerInvariant();
            VerifySha256(file, $"{good}  x.zip\n", "x.zip");
            Check("checksum accepted", true);
            Check("wrong checksum rejected", Throws(() => VerifySha256(file, $"{new string('0', 64)}  x.zip\n", "x.zip")));
            Check("missing entry rejected", Throws(() => VerifySha256(file, $"{good}  other.zip\n", "x.zip")));

            var evil = Path.Combine(tmp, "evil.zip");
            using (var z = ZipFile.Open(evil, ZipArchiveMode.Create)) z.CreateEntry("..\\..\\escaped.txt");
            Check("zip-slip rejected", Throws(() => SafeExtract(evil, Path.Combine(tmp, "out"))));
            Check("nothing written outside", !File.Exists(Path.Combine(tmp, "escaped.txt")));

            var ok = Path.Combine(tmp, "ok.zip");
            using (var z = ZipFile.Open(ok, ZipArchiveMode.Create)) z.CreateEntry("DennsHubCompanion.exe");
            SafeExtract(ok, Path.Combine(tmp, "stage"));
            Check("normal zip extracts", File.Exists(Path.Combine(tmp, "stage", "DennsHubCompanion.exe")));
        }
        finally { try { Directory.Delete(tmp, true); } catch { } }
        Console.WriteLine(failed == 0 ? "ALL OK" : $"{failed} FAILED");
        return failed == 0 ? 0 : 1;
    }
}
