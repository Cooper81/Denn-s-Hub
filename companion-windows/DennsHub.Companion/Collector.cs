// Copyright (c) 2026 Cooper81 - MIT License
using System.Diagnostics;
using System.Globalization;
using System.Net.NetworkInformation;
using LibreHardwareMonitor.Hardware;

namespace DennsHub.Companion;

public sealed record Detail(string Label, string Value);

/// <summary>Same shape the hub expects on /api/ingest/{tile}.</summary>
public sealed record TilePayload(double? Value, string Unit, double? Percent, string Text, List<Detail> Details, string? Sub = null);

/// <summary>Reads PC sensors (LibreHardwareMonitor) and builds one payload per hub tile.</summary>
public sealed class Collector : IDisposable
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    readonly Computer _pc = new()
    {
        IsCpuEnabled = true, IsGpuEnabled = true, IsMemoryEnabled = true,
        IsStorageEnabled = true, IsMotherboardEnabled = true, IsControllerEnabled = false, IsNetworkEnabled = false,
    };

    long _lastRx, _lastTx;
    DateTime _lastNet = DateTime.UtcNow;
    int _processCount, _tick;

    public bool HasTemperatures { get; private set; }

    /// <summary>Claude Code usage estimate from the local logs.</summary>
    public ClaudeUsage Claude { get; } = new();

    public Collector()
    {
        try { _pc.Open(); } catch { /* sensors unavailable: tiles fall back to what Windows offers */ }
        (_lastRx, _lastTx) = NetTotals();
    }

    public void Dispose() { try { _pc.Close(); } catch { } }

    IEnumerable<IHardware> AllHardware(IEnumerable<IHardware>? list = null)
    {
        foreach (var h in list ?? _pc.Hardware)
        {
            yield return h;
            foreach (var s in AllHardware(h.SubHardware)) yield return s;
        }
    }

    static IEnumerable<ISensor> Sensors(IHardware h, SensorType t) => h.Sensors.Where(s => s.SensorType == t && s.Value.HasValue);

    /// <summary>Temperature sensors with a plausible value (without admin rights some report 0).</summary>
    static IEnumerable<ISensor> Temps(IHardware h) => Sensors(h, SensorType.Temperature).Where(s => s.Value > 1 && s.Value < 150);

    static string F(double v, int d = 0) => v.ToString("F" + d, Inv);

    /// <summary>Tiles added in the editor ("value from the PC"). Set by the tray app from the settings.</summary>
    public IReadOnlyDictionary<string, PcValueSource> PcValues { get; set; } = new Dictionary<string, PcValueSource>();

    /// <summary>One payload for a custom tile. Never throws: a problem becomes a readable tile text.</summary>
    public static TilePayload ReadPcValue(PcValueSource src)
    {
        try
        {
            if (src.Type == "disk")
            {
                var letter = (src.Arg.Trim().TrimEnd(':', '\\') + "C")[..1].ToUpperInvariant();
                var dr = new DriveInfo(letter);
                if (!dr.IsReady) return new(null, "", null, "nicht bereit", new() { new("Laufwerk", letter + ":") }, "Laufwerk nicht bereit");
                double total = dr.TotalSize / 1e9, free = dr.AvailableFreeSpace / 1e9;
                var used = total > 0 ? (1 - free / total) * 100 : 0;
                return new(Math.Round(used), "%", used, F(used) + " %", new()
                    { new("Laufwerk", letter + ":"), new("Gesamt", F(total) + " GB"), new("Frei", F(free) + " GB") }, F(free) + " GB frei");
            }
            if (src.Type == "file")
            {
                using var fs = new FileStream(src.Arg, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                using var rd = new StreamReader(fs);
                var line = (rd.ReadLine() ?? "").Trim();
                if (line.Length > 60) line = line[..60];
                var det = new List<Detail> { new("Datei", Path.GetFileName(src.Arg)), new("Inhalt", line.Length == 0 ? "(leer)" : line) };
                if (double.TryParse(line.Replace(',', '.'), NumberStyles.Float, Inv, out var num))
                    return new(num, src.Unit, null, (F(num, num % 1 == 0 ? 0 : 1) + " " + src.Unit).Trim(), det);
                return new(null, "", null, line.Length == 0 ? "–" : line, det);
            }
        }
        catch (Exception e) { return new(null, "", null, "Fehler", new() { new("Problem", e.Message) }, "nicht lesbar"); }
        return new(null, "", null, "?", new());
    }

    public Dictionary<string, TilePayload> Collect()
    {
        foreach (var h in AllHardware()) { try { h.Update(); } catch { } }
        if (_tick++ % 10 == 0) _processCount = SafeProcessCount();

        var result = new Dictionary<string, TilePayload>();
        var temps = new List<Detail>();
        double? cpuTemp = null, gpuTemp = null;

        // ---- CPU ----
        var cpu = AllHardware().FirstOrDefault(h => h.HardwareType == HardwareType.Cpu);
        if (cpu != null)
        {
            var load = Sensors(cpu, SensorType.Load).FirstOrDefault(s => s.Name == "CPU Total")?.Value;
            var clocks = Sensors(cpu, SensorType.Clock).Where(s => s.Name.StartsWith("CPU Core")).Select(s => (double)s.Value!).ToList();
            cpuTemp = Temps(cpu)
                .OrderBy(s => s.Name.Contains("Package") || s.Name.Contains("Tctl") || s.Name.Contains("Tdie") || s.Name.Contains("Max") ? 0 : 1)
                .Select(s => s.Value).FirstOrDefault();
            if (load.HasValue)
            {
                var d = new List<Detail> { new("Prozessor", cpu.Name), new("Threads", Environment.ProcessorCount.ToString()) };
                if (clocks.Count > 0) d.Add(new("Takt", F(clocks.Average() / 1000, 2) + " GHz"));
                if (cpuTemp.HasValue) d.Add(new("Temperatur", F(cpuTemp.Value) + " °C"));
                d.Add(new("Prozesse", _processCount.ToString()));
                result["cpu"] = new(Math.Round(load.Value), "%", load.Value, F(load.Value) + " %", d);
            }
        }

        // ---- RAM ----
        var mem = AllHardware().FirstOrDefault(h => h.HardwareType == HardwareType.Memory);
        if (mem != null)
        {
            var pct = Sensors(mem, SensorType.Load).FirstOrDefault(s => s.Name == "Memory")?.Value;
            var used = Sensors(mem, SensorType.Data).FirstOrDefault(s => s.Name == "Memory Used")?.Value;
            var free = Sensors(mem, SensorType.Data).FirstOrDefault(s => s.Name == "Memory Available")?.Value;
            if (pct.HasValue)
            {
                var d = new List<Detail>();
                if (used.HasValue) d.Add(new("Belegt", F(used.Value, 1) + " GB"));
                if (free.HasValue) d.Add(new("Frei", F(free.Value, 1) + " GB"));
                if (used.HasValue && free.HasValue) d.Add(new("Gesamt", F(used.Value + free.Value) + " GB"));
                var virt = Sensors(mem, SensorType.Load).FirstOrDefault(s => s.Name == "Virtual Memory")?.Value;
                if (virt.HasValue) d.Add(new("Auslagerung", F(virt.Value) + " %"));
                result["ram"] = new(Math.Round(pct.Value), "%", pct.Value, F(pct.Value) + " %", d);
            }
        }

        // ---- Disks ----
        var drives = DriveInfo.GetDrives().Where(x => x.DriveType == DriveType.Fixed && x.IsReady).ToList();
        if (drives.Count > 0)
        {
            var d = new List<Detail>();
            double worst = 0;
            foreach (var dr in drives)
            {
                double totalGb = dr.TotalSize / 1e9, freeGb = dr.AvailableFreeSpace / 1e9;
                var usedPct = totalGb > 0 ? (1 - freeGb / totalGb) * 100 : 0;
                worst = Math.Max(worst, usedPct);
                d.Add(new($"{dr.Name.TrimEnd('\\')} ({F(totalGb)} GB)", $"{F(usedPct)} % belegt · {F(freeGb)} GB frei"));
            }
            result["disk"] = new(Math.Round(worst), "%", worst, F(worst) + " %", d);
        }

        // ---- GPU ----
        var gpus = AllHardware().Where(h => h.HardwareType is HardwareType.GpuNvidia or HardwareType.GpuAmd or HardwareType.GpuIntel)
            .OrderBy(h => h.HardwareType == HardwareType.GpuIntel ? 1 : 0).ToList();
        var gpu = gpus.FirstOrDefault();
        if (gpu != null)
        {
            var gload = Sensors(gpu, SensorType.Load).FirstOrDefault(s => s.Name == "GPU Core")?.Value;
            gpuTemp = Temps(gpu).FirstOrDefault(s => s.Name == "GPU Core")?.Value;
            var vUsed = Sensors(gpu, SensorType.SmallData).FirstOrDefault(s => s.Name == "GPU Memory Used")?.Value;
            var vTotal = Sensors(gpu, SensorType.SmallData).FirstOrDefault(s => s.Name == "GPU Memory Total")?.Value;
            var clock = Sensors(gpu, SensorType.Clock).FirstOrDefault(s => s.Name == "GPU Core")?.Value;
            if (gload.HasValue)
            {
                var d = new List<Detail> { new("Grafikkarte", gpu.Name) };
                if (vUsed.HasValue && vTotal.HasValue) d.Add(new("VRAM", $"{F(vUsed.Value / 1024, 1)} / {F(vTotal.Value / 1024, 1)} GB"));
                if (gpuTemp.HasValue) d.Add(new("Temperatur", F(gpuTemp.Value) + " °C"));
                if (clock.HasValue) d.Add(new("Takt", F(clock.Value) + " MHz"));
                result["gpu"] = new(Math.Round(gload.Value), "%", gload.Value, F(gload.Value) + " %", d);
            }
        }

        // ---- Temperatures / fans ----
        if (cpuTemp.HasValue) temps.Add(new("CPU", F(cpuTemp.Value) + " °C"));
        if (gpuTemp.HasValue) temps.Add(new("GPU", F(gpuTemp.Value) + " °C"));
        foreach (var st in AllHardware().Where(h => h.HardwareType == HardwareType.Storage))
        {
            var t = Temps(st).Select(s => s.Value).FirstOrDefault();
            if (t.HasValue) temps.Add(new(st.Name, F(t.Value) + " °C"));
        }
        foreach (var fan in AllHardware().SelectMany(h => Sensors(h, SensorType.Fan)).Where(s => s.Value > 0).Take(3))
            temps.Add(new(fan.Name, F(fan.Value!.Value) + " U/min"));
        var main = cpuTemp ?? gpuTemp;
        HasTemperatures = main.HasValue;
        if (main.HasValue)
            result["temp"] = new(Math.Round(main.Value), "°C", main.Value, F(main.Value) + " °C", temps);

        // ---- Network ----
        var (rx, tx) = NetTotals();
        var now = DateTime.UtcNow;
        var secs = Math.Max(0.2, (now - _lastNet).TotalSeconds);
        double down = Math.Max(0, (rx - _lastRx) / secs / 1e6), up = Math.Max(0, (tx - _lastTx) / secs / 1e6);
        (_lastRx, _lastTx, _lastNet) = (rx, tx, now);
        var nic = NetworkInterface.GetAllNetworkInterfaces()
            .Where(n => n.OperationalStatus == OperationalStatus.Up && n.NetworkInterfaceType is not (NetworkInterfaceType.Loopback or NetworkInterfaceType.Tunnel))
            .OrderByDescending(n => n.Speed).FirstOrDefault();
        var nd = new List<Detail> { new("Download", F(down, 1) + " MB/s"), new("Upload", F(up, 1) + " MB/s") };
        if (nic != null) { nd.Add(new("Adapter", nic.Name)); nd.Add(new("Link", F(nic.Speed / 1e6) + " MBit/s")); }
        result["net"] = new(Math.Round(down, 1), "MB/s", Math.Min(100, down), "↓ " + F(down, 1) + " MB/s", nd);

        // ---- custom "value from the PC" tiles ----
        foreach (var (id, src) in PcValues) result[id] = ReadPcValue(src);

        // ---- Claude usage (only when Claude Code logs exist on this PC) ----
        try { var claude = Claude.Compute(); if (claude != null) result["claude"] = claude; } catch { }

        return result;
    }

    static (long rx, long tx) NetTotals()
    {
        long rx = 0, tx = 0;
        foreach (var n in NetworkInterface.GetAllNetworkInterfaces())
        {
            if (n.OperationalStatus != OperationalStatus.Up || n.NetworkInterfaceType is NetworkInterfaceType.Loopback or NetworkInterfaceType.Tunnel) continue;
            try { var s = n.GetIPv4Statistics(); rx += s.BytesReceived; tx += s.BytesSent; } catch { }
        }
        return (rx, tx);
    }

    static int SafeProcessCount()
    {
        try { var p = Process.GetProcesses(); var n = p.Length; foreach (var x in p) x.Dispose(); return n; } catch { return 0; }
    }
}
