// Copyright (c) 2026 Cooper81 - MIT License
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace DennsHub.Companion;

/// <summary>Talks to the hub over the local network (REST + Bearer token).</summary>
public sealed class HubClient : IDisposable
{
    static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
    readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(4) };
    readonly string _baseUrl;

    public HubClient(string baseUrl, string token)
    {
        _baseUrl = baseUrl.TrimEnd('/');
        _http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", token);
    }

    public void Dispose() => _http.Dispose();

    /// <summary>Returns null on success, otherwise a short German error message.</summary>
    public async Task<string?> CheckAsync()
    {
        try
        {
            var r = await _http.GetAsync($"{_baseUrl}/api/health");
            return r.IsSuccessStatusCode ? null : $"Hub antwortet mit {(int)r.StatusCode}";
        }
        catch (Exception e) { return Describe(e); }
    }

    /// <summary>Asks the hub whether a newer version is available (no token needed).</summary>
    public async Task<(bool Available, string? Latest, string Current, string? Error)> GetUpdateAsync()
    {
        try
        {
            using var doc = JsonDocument.Parse(await _http.GetStringAsync($"{_baseUrl}/api/update"));
            var r = doc.RootElement;
            var err = r.TryGetProperty("error", out var e) ? e.GetString() : null;
            return (r.GetProperty("available").GetBoolean(),
                    r.TryGetProperty("latest", out var l) && l.ValueKind == JsonValueKind.String ? l.GetString() : null,
                    r.GetProperty("current").GetString() ?? "?", string.IsNullOrEmpty(err) ? null : err);
        }
        catch (Exception e) { return (false, null, "?", Describe(e)); }
    }

    /// <summary>Asks the hub to check GitHub right now (so the answer is not up to 6 hours old).</summary>
    public async Task CheckHubUpdateNowAsync()
    {
        try { using var r = await _http.PostAsync($"{_baseUrl}/api/update/check", null); } catch { }
    }

    /// <summary>Closes an app that is running on the Pi display (e.g. IPTV) so the dashboard is visible again.</summary>
    public async Task<string?> StopAppsAsync()
    {
        try
        {
            using var r = await _http.PostAsync($"{_baseUrl}/api/apps/stop", null);
            return r.IsSuccessStatusCode ? null : r.StatusCode == System.Net.HttpStatusCode.Forbidden ? "Token falsch" : $"Hub antwortet mit {(int)r.StatusCode}";
        }
        catch (Exception e) { return Describe(e); }
    }

    /// <summary>Asks the Pi to install the available update. Returns null on success, otherwise an error message.</summary>
    public async Task<string?> RequestUpdateAsync()
    {
        try
        {
            using var r = await _http.PostAsync($"{_baseUrl}/api/update/apply", null);
            return r.IsSuccessStatusCode ? null : r.StatusCode == System.Net.HttpStatusCode.Conflict ? "Kein Update verfügbar" : $"Hub antwortet mit {(int)r.StatusCode}";
        }
        catch (Exception e) { return Describe(e); }
    }

    /// <summary>Pushes all tiles. Returns null on success, otherwise an error message.</summary>
    public async Task<string?> PushAsync(Dictionary<string, TilePayload> tiles)
    {
        try
        {
            foreach (var (id, payload) in tiles)
            {
                using var content = new StringContent(JsonSerializer.Serialize(payload, Json), Encoding.UTF8, "application/json");
                var r = await _http.PostAsync($"{_baseUrl}/api/ingest/{id}", content);
                if (r.StatusCode == System.Net.HttpStatusCode.Unauthorized) return "Token falsch";
                if (r.StatusCode == System.Net.HttpStatusCode.ServiceUnavailable) return "Hub hat noch kein Token konfiguriert";
                if (!r.IsSuccessStatusCode && r.StatusCode != System.Net.HttpStatusCode.NotFound) return $"Hub antwortet mit {(int)r.StatusCode}";
            }
            return null;
        }
        catch (Exception e) { return Describe(e); }
    }

    static string Describe(Exception e) => e switch
    {
        TaskCanceledException => "Hub nicht erreichbar (Zeitüberschreitung)",
        HttpRequestException => "Hub nicht erreichbar",
        _ => e.Message,
    };
}
