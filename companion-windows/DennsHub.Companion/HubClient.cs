// Copyright (c) 2026 Cooper81 - MIT License
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace DennsHub.Companion;

/// <summary>Talks to the hub over the local network (REST + Bearer token).</summary>
public sealed class HubClient : IDisposable
{
    static readonly JsonSerializerOptions Json = new() { PropertyNamingPolicy = JsonNamingPolicy.CamelCase };
    readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(4) };
    readonly string _baseUrl;

    public string BaseUrl => _baseUrl;
    public string BearerToken { get; }

    public HubClient(string baseUrl, string token)
    {
        _baseUrl = baseUrl.TrimEnd('/');
        BearerToken = token;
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

    // ---------- editor ----------

    /// <summary>Generic call for the editor. Returns the JSON answer (or null) and a short German error (or null).</summary>
    async Task<(JsonNode? Body, string? Error)> SendAsync(HttpMethod method, string path, JsonNode? body = null)
    {
        try
        {
            using var req = new HttpRequestMessage(method, _baseUrl + path);
            if (body != null) req.Content = new StringContent(body.ToJsonString(), Encoding.UTF8, "application/json");
            using var r = await _http.SendAsync(req);
            var text = await r.Content.ReadAsStringAsync();
            JsonNode? json = null;
            try { json = string.IsNullOrWhiteSpace(text) ? null : JsonNode.Parse(text); } catch { }
            if (r.IsSuccessStatusCode) return (json, null);
            if (r.StatusCode is System.Net.HttpStatusCode.Forbidden or System.Net.HttpStatusCode.Unauthorized) return (null, "Token falsch");
            var detail = json?["detail"]?.GetValue<string>();
            return (null, detail ?? $"Hub antwortet mit {(int)r.StatusCode} (ist der Hub aktuell? Hub-Update prüfen)");
        }
        catch (Exception e) { return (null, Describe(e)); }
    }

    public Task<(JsonNode? Body, string? Error)> GetTileConfigAsync() => SendAsync(HttpMethod.Get, "/api/config/tiles");
    public async Task<string?> ChangeTileAsync(string id, JsonObject changes) => (await SendAsync(HttpMethod.Put, $"/api/config/tiles/{Uri.EscapeDataString(id)}", changes)).Error;
    public Task<(JsonNode? Body, string? Error)> AddTileAsync(JsonObject spec) => SendAsync(HttpMethod.Post, "/api/config/tiles", spec);
    public async Task<string?> DeleteTileAsync(string id) => (await SendAsync(HttpMethod.Delete, $"/api/config/tiles/{Uri.EscapeDataString(id)}")).Error;

    /// <summary>kind: web | binary. Web apps are done at once; programs install in the background (see GetInstallStatusAsync).</summary>
    public Task<(JsonNode? Body, string? Error)> InstallAppAsync(JsonObject spec) => SendAsync(HttpMethod.Post, "/api/apps/install", spec);
    /// <summary>Installs or updates an app of the hub's config that has a release source (Denn's IPTV).</summary>
    public Task<(JsonNode? Body, string? Error)> InstallSourceAsync(string appId) => SendAsync(HttpMethod.Post, $"/api/apps/{Uri.EscapeDataString(appId)}/install");
    /// <summary>Changes an app: "url" (web apps only) and/or "icon_url" (picture on the tile, "" = the app's own).</summary>
    public async Task<string?> ChangeAppAsync(string appId, JsonObject changes) =>
        (await SendAsync(HttpMethod.Put, $"/api/apps/{Uri.EscapeDataString(appId)}", changes)).Error;
    public Task<(JsonNode? Body, string? Error)> GetInstallStatusAsync() => SendAsync(HttpMethod.Get, "/api/apps/install/status");

    /// <summary>action: restart-hub | reboot | poweroff</summary>
    public async Task<string?> SystemAsync(string action) => (await SendAsync(HttpMethod.Post, $"/api/system/{action}")).Error;

    static string Describe(Exception e) => e switch
    {
        TaskCanceledException => "Hub nicht erreichbar (Zeitüberschreitung)",
        HttpRequestException => "Hub nicht erreichbar",
        _ => e.Message,
    };
}
