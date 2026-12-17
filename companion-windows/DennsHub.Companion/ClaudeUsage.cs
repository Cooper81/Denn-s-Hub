// Copyright (c) 2026 Cooper81 - MIT License
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace DennsHub.Companion;

/// <summary>
/// Estimates Claude Code usage from the local logs (~/.claude/projects/**/*.jsonl): the rolling 5-hour session window and the
/// last 7 days. This is an ESTIMATE - Anthropic publishes no API for subscription limits, and chats in the Claude app or
/// browser are not in these logs. Percentages are relative to a limit you set, or (automatic) to your own highest past usage.
/// </summary>
public sealed class ClaudeUsage
{
    sealed record Entry(DateTime Time, string Model, long Input, long Output, long CacheCreate, long CacheRead)
    {
        /// <summary>Tokens that count towards usage: cache reads are excluded (they are separate and very cheap).</summary>
        public long Counted => Input + Output + CacheCreate;
    }

    sealed class Block
    {
        public DateTime Start, End, Last;
        public long Tokens;
    }

    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    static readonly TimeSpan SessionLength = TimeSpan.FromHours(5);
    const int KeepDays = 35;

    readonly Dictionary<string, Entry> _entries = new();
    readonly Dictionary<string, long> _offsets = new();
    DateTime _lastScan = DateTime.MinValue, _cachedAt = DateTime.MinValue;
    TilePayload? _cached;

    /// <summary>Limits in tokens. 0 = automatic (highest session / 7-day total seen in the logs).</summary>
    public double SessionLimit { get; set; }
    public double WeekLimit { get; set; }

    static IEnumerable<string> Roots()
    {
        var env = Environment.GetEnvironmentVariable("CLAUDE_CONFIG_DIR");
        if (!string.IsNullOrWhiteSpace(env))
            foreach (var p in env.Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
                yield return Path.Combine(p.Trim(), "projects");
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        yield return Path.Combine(home, ".claude", "projects");
        yield return Path.Combine(home, ".config", "claude", "projects");
    }

    // ---------- reading the logs (incremental: only new bytes since the last scan) ----------

    void Scan()
    {
        var cutoff = DateTime.UtcNow.AddDays(-KeepDays);
        foreach (var root in Roots().Where(Directory.Exists).Distinct(StringComparer.OrdinalIgnoreCase))
        {
            List<string> files;
            try { files = Directory.EnumerateFiles(root, "*.jsonl", SearchOption.AllDirectories).ToList(); }
            catch { continue; }
            foreach (var f in files)
            {
                try { ReadNew(f, cutoff); } catch { /* file busy or unreadable: try again next time */ }
            }
        }
    }

    void ReadNew(string path, DateTime cutoff)
    {
        var info = new FileInfo(path);
        if (info.LastWriteTimeUtc < cutoff) return;
        _offsets.TryGetValue(path, out var offset);
        if (info.Length < offset) offset = 0; // file was rewritten
        using var fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        var chunk = 8 * 1024 * 1024;
        while (offset < fs.Length)
        {
            var want = (int)Math.Min(chunk, fs.Length - offset);
            var buf = new byte[want];
            fs.Seek(offset, SeekOrigin.Begin);
            var read = 0;
            while (read < want) { var n = fs.Read(buf, read, want - read); if (n <= 0) break; read += n; }
            var end = read > 0 ? Array.LastIndexOf(buf, (byte)'\n', read - 1) : -1;
            if (end < 0)
            {
                if (read == want && want == chunk && chunk < 256 * 1024 * 1024) { chunk *= 2; continue; } // a very long line
                break; // last line is still being written
            }
            foreach (var line in Encoding.UTF8.GetString(buf, 0, end + 1).Split('\n'))
                if (line.Length > 0) ParseLine(line);
            offset += end + 1;
        }
        _offsets[path] = offset;
    }

    void ParseLine(string line)
    {
        if (!line.Contains("\"usage\"", StringComparison.Ordinal)) return;
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            if (!root.TryGetProperty("type", out var type) || type.GetString() != "assistant") return;
            if (!root.TryGetProperty("message", out var msg) || !msg.TryGetProperty("usage", out var u)) return;
            if (!root.TryGetProperty("timestamp", out var ts) ||
                !DateTime.TryParse(ts.GetString(), Inv, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var time)) return;

            var model = msg.TryGetProperty("model", out var m) ? m.GetString() ?? "" : "";
            if (model.StartsWith("<")) return; // synthetic entries
            long L(string name) => u.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt64() : 0;
            var entry = new Entry(time, model, L("input_tokens"), L("output_tokens"), L("cache_creation_input_tokens"), L("cache_read_input_tokens"));

            // The same API response is logged several times (streaming): keep the most complete one.
            var id = msg.TryGetProperty("id", out var i) ? i.GetString() : null;
            var req = root.TryGetProperty("requestId", out var r) ? r.GetString() : null;
            var key = id != null || req != null ? $"{id}:{req}" : $"{time.Ticks}:{model}:{entry.Output}";
            if (!_entries.TryGetValue(key, out var old) || entry.Output >= old.Output) _entries[key] = entry;
        }
        catch { /* skip malformed lines */ }
    }

    // ---------- numbers for the tile ----------

    static string F(double v, int d = 0) => v.ToString("F" + d, Inv);

    static string Tok(double v) => v >= 1e6 ? F(v / 1e6, 2) + " Mio" : v >= 1e3 ? F(v / 1e3) + " Tsd" : F(v);

    static string Span(TimeSpan t) => t.TotalMinutes < 1 ? "unter 1 min" : t.TotalHours >= 1 ? $"{(int)t.TotalHours} h {t.Minutes} min" : $"{t.Minutes} min";

    /// <summary>Null when there are no Claude Code logs on this PC (the tile then stays offline).</summary>
    public TilePayload? Compute()
    {
        var now = DateTime.UtcNow;
        if ((now - _lastScan).TotalSeconds > 15) { Scan(); _lastScan = now; }
        if (_cached != null && (now - _cachedAt).TotalSeconds < 10) return _cached;

        var from = now.AddDays(-KeepDays);
        var list = _entries.Values.Where(e => e.Time >= from).OrderBy(e => e.Time).ToList();
        if (list.Count == 0) return _cached = null;

        // 5-hour session blocks (ccusage rule): a block starts at the first message (rounded down to the hour)
        // and lasts 5 hours; a new one starts after it ends or after a 5 h gap.
        var blocks = new List<Block>();
        Block? cur = null;
        foreach (var e in list)
        {
            if (cur == null || e.Time >= cur.End || e.Time - cur.Last >= SessionLength)
            {
                var start = new DateTime(e.Time.Year, e.Time.Month, e.Time.Day, e.Time.Hour, 0, 0, DateTimeKind.Utc);
                blocks.Add(cur = new Block { Start = start, End = start + SessionLength });
            }
            cur.Tokens += e.Counted;
            cur.Last = e.Time;
        }
        var active = blocks[^1].End > now ? blocks[^1] : null;
        long sessionTokens = active?.Tokens ?? 0;
        var autoSession = Math.Max(1, blocks.Max(b => b.Tokens));
        var sessionLimit = SessionLimit > 0 ? SessionLimit : autoSession;

        // last 7 days; automatic limit = highest 7-day total at the end of any day in the last 4 weeks
        long Sum(DateTime fromT, DateTime toT) => list.Where(e => e.Time > fromT && e.Time <= toT).Sum(e => e.Counted);
        var week = list.Where(e => e.Time > now.AddDays(-7)).ToList();
        long weekTokens = week.Sum(e => e.Counted);
        long autoWeek = weekTokens;
        for (var d = 1; d <= 28; d++) autoWeek = Math.Max(autoWeek, Sum(now.AddDays(-d - 7), now.AddDays(-d)));
        autoWeek = Math.Max(1, autoWeek);
        var weekLimit = WeekLimit > 0 ? WeekLimit : autoWeek;

        var sp = sessionTokens / sessionLimit * 100;
        var wp = weekTokens / weekLimit * 100;
        var localMidnight = DateTime.Now.Date.ToUniversalTime();
        long today = list.Where(e => e.Time >= localMidnight).Sum(e => e.Counted);
        long month = list.Where(e => e.Time > now.AddDays(-30)).Sum(e => e.Counted);

        string remaining = active != null ? Span(active.End - now) : "";
        var d2 = new List<Detail>
        {
            new("Session (5 h)", $"{Tok(sessionTokens)} · {F(sp)} %"),
            new("Session-Reset", active != null ? "in " + remaining : "kein aktives Fenster"),
            new("Woche (7 Tage)", $"{Tok(weekTokens)} · {F(wp)} %"),
            new("Heute", Tok(today)),
            new("Monat (30 Tage)", Tok(month)),
        };
        foreach (var (name, key) in new[] { ("Opus", "opus"), ("Sonnet", "sonnet"), ("Haiku", "haiku") })
        {
            var t = week.Where(e => e.Model.Contains(key, StringComparison.OrdinalIgnoreCase)).Sum(e => e.Counted);
            if (t > 0) d2.Add(new($"{name} (Woche)", Tok(t)));
        }
        var other = week.Where(e => !new[] { "opus", "sonnet", "haiku" }.Any(k => e.Model.Contains(k, StringComparison.OrdinalIgnoreCase))).Sum(e => e.Counted);
        if (other > 0) d2.Add(new("Andere Modelle (Woche)", Tok(other)));
        d2.Add(new("Cache gelesen (Woche)", Tok(week.Sum(e => e.CacheRead))));
        d2.Add(new("Limit Session", $"{Tok(sessionLimit)} ({(SessionLimit > 0 ? "manuell" : "automatisch")})"));
        var history = (now - list[0].Time).TotalDays;
        d2.Add(new("Limit Woche", $"{Tok(weekLimit)} ({(WeekLimit > 0 ? "manuell" : history < 14 ? "automatisch, noch wenig Verlauf" : "automatisch")})"));
        d2.Add(new("Letzte Aktivität", list[^1].Time.ToLocalTime().ToString("dd.MM. HH:mm", Inv)));
        d2.Add(new("Hinweis", "Schätzung aus lokalen Claude-Code-Logs"));

        var sub = active != null ? $"Woche {F(wp)} % · Reset in {remaining}" : $"Woche {F(wp)} % · Session frei";
        _cachedAt = now;
        return _cached = new TilePayload(sessionTokens, "Tokens", sp, F(sp) + " %", d2, sub);
    }
}
