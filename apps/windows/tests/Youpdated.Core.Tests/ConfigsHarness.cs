using System.Text.Json.Nodes;
using Microsoft.Extensions.Time.Testing;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public sealed record FakeConfig(string Name, bool Encrypted = false, bool Locked = false);

public sealed class FakeConfigs(IEnumerable<FakeConfig> configs, string defaultName)
{
    private const string Folder = "/Users/me/youpdated-tests";
    private readonly Lock _lock = new();

    public List<FakeConfig> Configs { get; } = [.. configs];

    public string Default { get; set; } = defaultName;

    public List<(string Name, FakeEngine Engine)> Engines { get; } = [];

    public List<string> Held { get; } = [];

    public Action<string, FakeEngine>? Launched { get; set; }

    public static EngineFiles Files(string name) => new($"{Folder}/configs/{name}.yaml", $"{Folder}/history/{name}-state.sqlite3");

    public IReadOnlyList<FakeEngine> For(string name) => [.. Engines.Where(each => each.Name == name).Select(each => each.Engine)];

    public IReadOnlyList<(string Name, JsonObject Request)> Requests(string op) =>
        [.. Engines.SelectMany(each => each.Engine.RequestsFor(op).Select(request => (each.Name, request)))];

    public FakeEngine Launch(EngineFiles? files)
    {
        var name = files is null ? Default : ConfigName.FromPath(files.Config)!.Value;
        var engine = new FakeEngine();
        Held.ForEach(engine.Hold);
        engine.Always("configs.list", _ => FakeEngine.Reply(List()));
        engine.Always("status", _ => files is null && DefaultError() is { } error
            ? FakeEngine.Error("config_error", error)
            : FakeEngine.Reply(Status(name)));
        engine.Always("config.init", _ =>
        {
            Change(all => all.Add(new FakeConfig(name)));
            return FakeEngine.Answer(Fixtures.Get("config.init/created"));
        });
        engine.Always("unlock", _ =>
        {
            Change(all => all[all.FindIndex(config => config.Name == name)] = new FakeConfig(name, Encrypted: true));
            return FakeEngine.Reply(new JsonObject { ["encrypted"] = new JsonObject { ["config"] = true, ["history"] = true } });
        });
        engine.Always("lock", _ =>
        {
            Change(all => all[all.FindIndex(config => config.Name == name)] = new FakeConfig(name, true, Locked: true));
            return FakeEngine.Reply(new JsonObject { ["locked"] = true });
        });
        engine.Always("encryption.enable", _ =>
        {
            Change(all => all[all.FindIndex(config => config.Name == name)] = new FakeConfig(name, Encrypted: true));
            return FakeEngine.Reply(new JsonObject { ["encrypted"] = new JsonObject { ["config"] = true, ["history"] = true } });
        });
        engine.Always("key.get", _ => FakeEngine.Reply(new JsonObject { ["key"] = $"{name}-key", ["key_id"] = null }));
        engine.Always("configs.set_default", request =>
        {
            Default = request["name"]!.GetValue<string>();
            return FakeEngine.Reply(new JsonObject { ["default"] = Default });
        });
        engine.Always("configs.rename", request =>
        {
            var (from, to) = (request["from"]!.GetValue<string>(), request["to"]!.GetValue<string>());
            Change(all => all[all.FindIndex(config => config.Name == from)] = all.First(config => config.Name == from) with { Name = to });
            Default = Default == from ? to : Default;
            return FakeEngine.Reply(new JsonObject { ["name"] = to });
        });
        engine.Always("configs.remove", request =>
        {
            var gone = request["name"]!.GetValue<string>();
            Change(all => all.RemoveAll(config => config.Name == gone));
            Default = Default == gone ? "default" : Default;
            return FakeEngine.Reply(new JsonObject { ["removed"] = gone });
        });
        engine.Always("configs.merge", request =>
        {
            var deletes = request["delete"]!.GetValue<bool>() && !request["test"]!.GetValue<bool>();
            var names = request["from"]!.AsArray().Select(source => source!["name"]!.GetValue<string>()).ToList();
            if (deletes)
            {
                Change(all => all.RemoveAll(config => names.Contains(config.Name)));
            }
            return FakeEngine.Reply(new JsonObject
            {
                ["merged"] = new JsonArray([.. names.Select(each => (JsonNode)new JsonObject
                {
                    ["name"] = each, ["added"] = new JsonArray(), ["skipped"] = new JsonArray(), ["settings"] = new JsonArray(),
                    ["plaintext"] = false, ["proxy"] = false, ["deleted"] = deletes, ["delete_error"] = null,
                })]),
            });
        });
        Launched?.Invoke(name, engine);
        Engines.Add((name, engine));
        return engine;
    }

    private void Change(Action<List<FakeConfig>> change)
    {
        lock (_lock)
        {
            change(Configs);
        }
    }

    private JsonObject Status(string name)
    {
        lock (_lock)
        {
            var status = (JsonObject)Fixtures.Get("status/ok").Reply.DeepClone();
            var config = Configs.FirstOrDefault(each => each.Name == name);
            status["config_path"] = Files(name).Config;
            status["history_path"] = Files(name).History;
            status["config_exists"] = config is not null;
            status["locked"] = config?.Locked == true;
            status["encrypted"] = new JsonObject { ["config"] = config?.Encrypted == true, ["history"] = config?.Encrypted == true };
            return status;
        }
    }

    private JsonObject List()
    {
        lock (_lock)
        {
            var rows = Configs.Select(config => Row(config, exists: true)).ToList();
            if (Configs.All(config => config.Name != "default"))
            {
                rows.Insert(0, Row(new FakeConfig("default"), exists: false));
            }
            return new JsonObject
            {
                ["configs"] = new JsonArray([.. rows]),
                ["default"] = Default,
                ["default_error"] = DefaultError(),
            };
        }
    }

    private string? DefaultError() =>
        Default == "default" || Configs.Any(config => config.Name == Default) ? null : $"no config named {Default}";

    private JsonNode Row(FakeConfig config, bool exists) => new JsonObject
    {
        ["name"] = config.Name, ["exists"] = exists, ["encrypted"] = config.Encrypted, ["default"] = config.Name == Default,
        ["config_path"] = Files(config.Name).Config, ["history_path"] = Files(config.Name).History, ["error"] = null,
    };
}

public sealed class ConfigsHarness : IAsyncDisposable
{
    public ConfigsHarness(
        SingleThread thread, IEnumerable<FakeConfig> list, string defaultName = "default", bool on = true, Func<LocalState, LocalState>? setUp = null)
    {
        Folder = new FakeConfigs(list, defaultName);
        LocalState.Save((setUp ?? (state => state))(new LocalState { UsesMultipleConfigs = on, SetUp = true, StartMenuOffered = true }));
        Time.SetLocalTimeZone(TimeZoneInfo.Utc);
        var services = new AppServices(
            thread, Time, Credentials, new FakeStartup(), new FakeUrlScheme(), Notifications, Shell, LocalState, new FakeIdleClock(),
            DataRemover, new HttpClient(), new Version(1, 0, 0));
        var preferences = new AppPreferences(LocalState);
        EngineHost Host(EngineTarget target) =>
            new(() => Folder.Launch(target.Files), new ClientInfo("Youpdated", "1.0.0", "windows"), Time);
        Configs = new ConfigsViewModel(
            (target, name) => new AppViewModel(Host(target), services, preferences, target, name),
            files => Host(new EngineTarget(files)), services, preferences);
        Configs.CloseWindowRequested += () => CloseWindowRequests++;
        Configs.ShowRequested += Shown.Add;
    }

    public FakeConfigs Folder { get; }

    public FakeTimeProvider Time { get; } = new(new DateTimeOffset(2026, 10, 29, 9, 0, 0, TimeSpan.Zero));

    public FakeCredentials Credentials { get; } = new();

    public FakeNotifications Notifications { get; } = new();

    public FakeShell Shell { get; } = new();

    public FakeDataRemover DataRemover { get; } = new();

    public MemoryLocalStateStore LocalState { get; } = new();

    public ConfigsViewModel Configs { get; }

    public int CloseWindowRequests { get; private set; }

    public List<AppViewModel> Shown { get; } = [];

    public AppViewModel this[string name] => Configs.Named(ConfigName.Parse(name)!)!;

    public IEnumerable<string> Names => Configs.Models.Select(model => model.ConfigName.Value);

    public IEnumerable<string> Tabs => Configs.Tabs.Select(model => model.ConfigName.Value);

    public static async Task Until(Func<bool> done)
    {
        for (var i = 0; i < 400 && !done(); i++)
        {
            await Task.Delay(5);
        }
        Assert.True(done());
    }

    public Task SettleAsync() =>
        Until(() => Configs.Models.All(model => !model.IsRunning || model.IsReady || model.IsLocked || model.EngineFailure is not null));

    public async Task LaunchAsync(bool window = true)
    {
        if (window)
        {
            Configs.WindowOpened();
        }
        await Configs.LaunchAsync();
        await Until(() => Configs.Configs.Count > 0);
        await SettleAsync();
    }

    public ValueTask DisposeAsync() => Configs.DisposeAsync();
}
