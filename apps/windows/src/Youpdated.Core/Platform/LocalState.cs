using System.Text.Json;
using System.Text.Json.Serialization;

namespace Youpdated.Core.Platform;

/// <summary>App storage next to config and history. Kept in %LOCALAPPDATA%\youpdated\app\state.json</summary>
public sealed record LocalState
{
    public DateTimeOffset? LastDigestAt { get; init; }

    /// <summary>Checks are paused until then; <see cref="DateTimeOffset.MaxValue"/> is until resumed</summary>
    public DateTimeOffset? PausedUntil { get; init; }

    /// <summary>First-launch setup ran: Start at login turned on, the Start menu offered</summary>
    public bool SetUp { get; init; }

    public bool StartMenuOffered { get; init; }

    /// <summary>The version that ran last</summary>
    public string? LastVersion { get; init; }

    public string? PendingUpdate { get; init; }

    public string? DownloadedInstaller { get; init; }

    /// <summary>Settings → View</summary>
    public ViewModels.ViewOptions? View { get; init; }

    /// <summary>Settings → Advanced: write errors to the app's log file. Off unless turned on</summary>
    public bool DiagnosticLog { get; init; }

    /// <summary>Settings → Advanced: no offers to watch Youpdated. Off unless turned on</summary>
    public bool HideSelfWatchSuggestions { get; init; }

    /// <summary>Settings → Privacy; null for <see cref="ViewModels.AutoLock.Defaults"/></summary>
    public ViewModels.AutoLock? AutoLock { get; init; }

    /// <summary>Settings → Advanced: off unless turned on</summary>
    public bool UsesMultipleConfigs { get; init; }

    /// <summary>The order of the configs' tabs and shortcuts, by name</summary>
    public IReadOnlyList<string> ConfigOrder { get; set; } = [];

    /// <summary>Settings → Configs, by name</summary>
    public IReadOnlyDictionary<string, ConfigOptions> Configs { get; set; } = new Dictionary<string, ConfigOptions>();

    /// <summary>Settings → View, while multiple configs are on</summary>
    public TabDetail TabDetail { get; init; }

    public bool ShowsCombined { get; set; } = true;

    public bool GroupsCombinedByConfig { get; init; }

    public ConfigOptions For(ViewModels.ConfigName name) => Configs.GetValueOrDefault(name.Value) ?? new ConfigOptions();

    public LocalState With(ViewModels.ConfigName name, Func<ConfigOptions, ConfigOptions> change) =>
        this with { Configs = new Dictionary<string, ConfigOptions>(Configs) { [name.Value] = change(For(name)) } };

    public LocalState Without(ViewModels.ConfigName name) =>
        this with { Configs = Configs.Where(entry => entry.Key != name.Value).ToDictionary() };
}

/// <summary>What the app stores about a config</summary>
/// <param name="OpensAtLaunch">Null until set: only the default config does</param>
/// <param name="ChecksWhenClosed">Null until set: only one that isn't encrypted does</param>
/// <param name="LastDigestAt">The config named <c>default</c> has <see cref="LocalState.LastDigestAt"/></param>
public sealed record ConfigOptions(bool? OpensAtLaunch = null, bool? ChecksWhenClosed = null, DateTimeOffset? LastDigestAt = null);

[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower, WriteIndented = true, UseStringEnumConverter = true)]
[JsonSerializable(typeof(LocalState))]
internal sealed partial class LocalStateJson : JsonSerializerContext;

public interface ILocalStateStore
{
    LocalState Load();

    void Save(LocalState state);

    void Delete();
}

/// <summary><see cref="LocalState"/> as a JSON file</summary>
public sealed class LocalStateFile(string path) : ILocalStateStore
{
    public string Path => path;

    public LocalState Load()
    {
        try
        {
            using var stream = File.OpenRead(path);
            return JsonSerializer.Deserialize(stream, LocalStateJson.Default.LocalState) ?? new LocalState();
        }
        catch (Exception exc) when (exc is IOException or UnauthorizedAccessException or JsonException)
        {
            // Missing or damaged: start over
            return new LocalState();
        }
    }

    public void Save(LocalState state)
    {
        Directory.CreateDirectory(System.IO.Path.GetDirectoryName(path)!);
        var temporary = path + ".tmp";
        File.WriteAllBytes(temporary, JsonSerializer.SerializeToUtf8Bytes(state, LocalStateJson.Default.LocalState));
        File.Move(temporary, path, overwrite: true);
    }

    public void Delete()
    {
        File.Delete(path);
    }
}

/// <summary>Kept in memory for tests</summary>
public sealed class MemoryLocalStateStore : ILocalStateStore
{
    public LocalState State { get; private set; } = new();

    public LocalState Load() => State;

    public void Save(LocalState state) => State = state;

    public void Delete() => State = new LocalState();
}
