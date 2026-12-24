using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization.Metadata;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public class ContractTests
{
    internal static readonly Dictionary<string, JsonTypeInfo> ReplyTypes = new()
    {
        ["hello"] = ContractJson.Default.HelloReply,
        ["unlock"] = ContractJson.Default.UnlockReply,
        ["lock"] = ContractJson.Default.LockReply,
        ["key.get"] = ContractJson.Default.KeyReply,
        ["encryption.enable"] = ContractJson.Default.EncryptionReply,
        ["encryption.change"] = ContractJson.Default.EncryptionReply,
        ["encryption.disable"] = ContractJson.Default.EncryptionReply,
        ["status"] = ContractJson.Default.StatusReply,
        ["check"] = ContractJson.Default.CheckReply,
        ["inbox.list"] = ContractJson.Default.InboxListReply,
        ["inbox.mark"] = ContractJson.Default.InboxMarkReply,
        ["inbox.snooze"] = ContractJson.Default.InboxSnoozeReply,
        ["inbox.delete"] = ContractJson.Default.InboxDeleteReply,
        ["upcoming.list"] = ContractJson.Default.UpcomingListReply,
        ["targets.list"] = ContractJson.Default.TargetsListReply,
        ["targets.preview"] = ContractJson.Default.PreviewReply,
        ["targets.add"] = ContractJson.Default.TargetsAddReply,
        ["targets.remove"] = ContractJson.Default.TargetsRemoveReply,
        ["import.preview"] = ContractJson.Default.ImportPreviewReply,
        ["import.apply"] = ContractJson.Default.ImportApplyReply,
        ["settings.get"] = ContractJson.Default.SettingsReply,
        ["settings.set"] = ContractJson.Default.SettingsReply,
        ["privacy.get"] = ContractJson.Default.PrivacyReply,
        ["privacy.set"] = ContractJson.Default.PrivacyReply,
        ["notify.get"] = ContractJson.Default.NotifyReply,
        ["notify.set"] = ContractJson.Default.NotifyReply,
        ["notify.test"] = ContractJson.Default.EmptyReply,
        ["priority.set"] = ContractJson.Default.PriorityReply,
        ["installed.set"] = ContractJson.Default.InstalledReply,
        ["pending.list"] = ContractJson.Default.PendingReply,
        ["pending.add"] = ContractJson.Default.PendingReply,
        ["pending.remove"] = ContractJson.Default.PendingReply,
        ["pending.resolve"] = ContractJson.Default.PendingResolveReply,
        ["problems.list"] = ContractJson.Default.ProblemsListReply,
        ["digest.send"] = ContractJson.Default.DigestReply,
        ["snapshot.write"] = ContractJson.Default.SnapshotReply,
        ["config.init"] = ContractJson.Default.ConfigInitReply,
        ["shutdown"] = ContractJson.Default.EmptyReply,
        ["icon.get"] = ContractJson.Default.IconReply,
        ["avatar.get"] = ContractJson.Default.IconReply,
        ["app.release"] = ContractJson.Default.AppReleaseReply,
        ["configs.list"] = ContractJson.Default.ConfigsReply,
        ["configs.set_default"] = ContractJson.Default.DefaultConfigReply,
        ["configs.rename"] = ContractJson.Default.RenameConfigReply,
        ["configs.remove"] = ContractJson.Default.RemoveConfigReply,
        ["configs.merge"] = ContractJson.Default.MergeReply,
        ["filters.get"] = ContractJson.Default.Filters,
        ["filters.set"] = ContractJson.Default.Filters,
        ["filters.preview"] = ContractJson.Default.FiltersPreview,
    };

    [Fact]
    public void EveryOpInHelloHasAModel()
    {
        var hello = Fixtures.Get("hello/ok").Reply["ops"]!.AsArray().Select(op => op!.GetValue<string>());
        Assert.Empty(hello.Except(ReplyTypes.Keys));
    }

    [Theory]
    [MemberData(nameof(Fixtures.Names), MemberType = typeof(Fixtures))]
    public void ReplyDecodes(string name)
    {
        var fixture = Fixtures.Get(name);
        var element = fixture.Reply.ToElement();
        if (fixture.Ok)
        {
            var reply = element.Deserialize(ReplyTypes[fixture.Op]);
            Assert.NotNull(reply);
        }
        else
        {
            var error = element.GetProperty("error").Deserialize(ContractJson.Default.EngineError);
            Assert.NotNull(error);
            Assert.False(string.IsNullOrEmpty(error.Code));
            Assert.False(string.IsNullOrEmpty(error.Message));
        }
    }

    [Theory]
    [MemberData(nameof(Fixtures.Names), MemberType = typeof(Fixtures))]
    public void EventsDecode(string name)
    {
        var fixture = Fixtures.Get(name);
        foreach (var raw in fixture.Events.Concat(fixture.After))
        {
            switch (raw["event"]!.GetValue<string>())
            {
                case ProgressEvent.Name:
                    var progress = raw.ToElement().Deserialize(ContractJson.Default.ProgressEvent)!;
                    Assert.InRange(progress.Done, 0, progress.Of);
                    break;
                case IconEvent.Name:
                    var icon = raw.ToElement().Deserialize(ContractJson.Default.IconEvent)!;
                    Assert.False(string.IsNullOrEmpty(icon.Target.Key));
                    break;
                default:
                    Assert.Fail($"an event kind the app doesn't know: {raw["event"]}");
                    break;
            }
        }
    }

    [Fact]
    public void WebhooksSayWhetherTheyShowInstalledVersions()
    {
        var reply = Fixtures.Get("notify.set/webhooks").Reply.ToElement().Deserialize(ContractJson.Default.NotifyReply)!;
        Assert.Equal([true, false], reply.Notify.Webhooks.Select(hook => hook.ShowInstalled));

        var older = JsonSerializer.Deserialize(
            """{"notify": {"webhooks": [{"url": "https://ntfy.sh/t", "format": null, "sends_as": "ntfy", "headers": [], "priority": "normal", "digest": true}], "command": null, "timeout": 30}}""",
            ContractJson.Default.NotifyReply)!;
        Assert.True(older.Notify.Webhooks[0].ShowInstalled);
        Assert.False(NotifyJson.ToJson(older.Notify.Webhooks[0]).ContainsKey("show_installed"));
    }

    [Fact]
    public void CheckReplyReadsAsTheFixtureSays()
    {
        var reply = Fixtures.Get("check/ok").Reply.ToElement().Deserialize(ContractJson.Default.CheckReply)!;

        Assert.Equal(new DateTimeOffset(2026, 10, 29, 8, 0, 6, TimeSpan.Zero), reply.CheckedAt);
        Assert.Equal(4, reply.New);
        var cpython = reply.Items.Single(item => item.Target == "github.com/python/cpython");
        Assert.Equal(Priority.High, cpython.Priority);
        Assert.Equal("v3.14.7", cpython.Version);
        Assert.Null(cpython.Body);
        Assert.Contains(reply.Items, item => item.Starred);
        Assert.Contains(reply.Items, item => item.Baseline && item.Read);
        Assert.Equal(AlertPriority.High, reply.Alerts[0].Priority);
        Assert.Equal("python/cpython", reply.Alerts[0].Target!.Display);
        Assert.Null(reply.Alerts[1].Target);
        Assert.Equal(Problem.SourceKind, reply.Errors[0].Kind);
        Assert.Equal(Problem.NotifyKind, reply.NotifyFailures[0].Kind);
    }

    [Fact]
    public void AmbiguousErrorCarriesChoices()
    {
        var error = Fixtures.Get("targets.preview/ambiguous").Reply["error"]!.ToElement()
            .Deserialize(ContractJson.Default.EngineError)!;
        Assert.Equal(ErrorCodes.Ambiguous, error.Code);
        Assert.Equal(["homebrew", "npm", "pypi"], error.Choices);
    }

    [Fact]
    public void SettingsDigestParsesAsALocalTime()
    {
        var reply = Fixtures.Get("settings.set/ok").Reply.ToElement().Deserialize(ContractJson.Default.SettingsReply)!;
        Assert.Equal(new TimeOnly(18, 0), reply.Settings.Digest);
        Assert.Null(Settings.Defaults.Digest);
    }

    [Fact]
    public void MissingRequiredFieldIsAProtocolError()
    {
        var reply = Fixtures.Get("inbox.mark/ids").Reply.DeepClone().AsObject();
        reply.Remove("unread");
        Assert.ThrowsAny<JsonException>(() => reply.ToElement().Deserialize(ContractJson.Default.InboxMarkReply));
    }

    [Fact]
    public void TargetsCarryTheirInstalledVersion()
    {
        var targets = Fixtures.Get("targets.list/ok").Reply.ToElement().Deserialize(ContractJson.Default.TargetsListReply)!.Targets;
        var cpython = Assert.Single(targets, t => t.Key == "github.com/python/cpython");
        Assert.Equal("3.14.5", cpython.Installed);
        Assert.True(cpython.UpdateAvailable);
        // from an engine before installed versions
        var target = Fixtures.Get("targets.list/ok").Reply["targets"]![0]!.DeepClone().AsObject();
        target.Remove("installed");
        target.Remove("update_available");
        var old = target.ToElement().Deserialize(ContractJson.Default.Target)!;
        Assert.Null(old.Installed);
        Assert.False(old.UpdateAvailable);
        Assert.True(old.Versioned);
        Assert.Equal("update", old.Noun);
    }

    [Fact]
    public void TargetsSayWhetherTheirItemsHaveVersions()
    {
        var targets = Fixtures.Get("targets.list/ok").Reply.ToElement().Deserialize(ContractJson.Default.TargetsListReply)!.Targets;
        var channel = Assert.Single(targets, t => t.Source == "youtube");
        Assert.False(channel.Versioned);
        Assert.Equal("video", channel.Noun);
        Assert.True(Assert.Single(targets, t => t.Key == "github.com/python/cpython").Versioned);
    }

    [Fact]
    public void UnknownFieldsAreIgnored()
    {
        var reply = Fixtures.Get("inbox.mark/ids").Reply.DeepClone().AsObject();
        reply["added_in_1_1"] = "whatever";
        Assert.NotNull(reply.ToElement().Deserialize(ContractJson.Default.InboxMarkReply));
    }

    [Fact]
    public void LastRunClientNamesTheClientThatChecked()
    {
        var reply = Fixtures.Get("status/other_client").Reply.ToElement().Deserialize(ContractJson.Default.StatusReply)!;
        Assert.Equal(RunBy.App, reply.LastRunBy);
        Assert.Equal("Update Checker", reply.LastRunClient);
        var cli = Fixtures.Get("status/cli_ran").Reply.ToElement().Deserialize(ContractJson.Default.StatusReply)!;
        Assert.Null(cli.LastRunClient);
    }

    [Fact]
    public void TimestampsWriteInTheContractFormat()
    {
        var local = new DateTimeOffset(2026, 10, 29, 10, 0, 6, 500, TimeSpan.FromHours(2));
        Assert.Equal("2026-10-29T08:00:06Z", TimestampConverter.ToWire(local));
    }

    private const string Key = "3q2+7wABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhs=";

    public static TheoryData<string> RequestCases() => [.. RequestsByFixture.Keys];

    private static readonly Dictionary<string, Func<EngineClient, Task>> RequestsByFixture = new()
    {
        ["hello/ok"] = client => client.HelloAsync(new ClientInfo("Youpdated", "1.0.0", "macos")),
        ["unlock/ok"] = client => client.UnlockAsync("correct horse"),
        ["unlock/key"] = client => client.UnlockWithKeyAsync(Key),
        ["key.get/ok"] = client => client.KeyGetAsync(),
        ["lock/ok"] = client => client.LockAsync(),
        ["status/ok"] = client => client.StatusAsync(),
        ["check/ok"] = client => client.CheckAsync(),
        ["check/targets"] = client => client.CheckAsync([new TargetKey("itch", "https://foo.itch.io/bar")]),
        ["inbox.list/page"] = client => client.InboxListAsync(new InboxQuery(UnreadOnly: true, Limit: 2)),
        ["inbox.mark/ids"] = client => client.InboxMarkAsync(["i_8f3a1c2e9b7d4a10"], read: true),
        ["inbox.mark/all"] = client => client.InboxMarkAllAsync(read: true),
        ["inbox.snooze/ok"] = client => client.InboxSnoozeAsync(["i_2b9e5d7f0c1a3e44"], 60),
        ["inbox.delete/ok"] = client => client.InboxDeleteAsync(["i_8f3a1c2e9b7d4a10"]),
        ["targets.list/ok"] = client => client.TargetsListAsync(),
        ["targets.preview/ok"] = client => client.TargetsPreviewAsync("https://github.com/python/cpython"),
        ["targets.preview/unreachable"] = client => client.TargetsPreviewAsync("wget", "homebrew", retry: false),
        ["targets.preview/picked"] = client => client.TargetsPreviewAsync("express", "npm"),
        ["targets.add/ok"] = client => client.TargetsAddAsync("git", ["python/cpython"]),
        ["targets.add/installed"] = client => client.TargetsAddAsync("pypi", ["django"], "5.1.4"),
        ["targets.remove/ok"] = client => client.TargetsRemoveAsync(new TargetKey("npm", "react"), wipe: false),
        ["targets.remove/wipe"] = client => client.TargetsRemoveAsync(new TargetKey("steam", "440"), wipe: true),
        ["import.preview/path"] = client => client.ImportPreviewAsync(new ImportSource.File("/Users/me/project/package.json")),
        ["import.preview/content"] = client => client.ImportPreviewAsync(new ImportSource.Content("httpx>=0.27\nrich\n", "requirements.txt")),
        ["import.apply/ok"] = client => client.ImportApplyAsync(new ImportSource.File("/Users/me/project/package.json")),
        ["settings.get/ok"] = client => client.SettingsGetAsync(),
        ["settings.set/ok"] = client => client.SettingsSetAsync(new SettingsPatch().Digest(new TimeOnly(18, 0))),
        ["privacy.get/ok"] = client => client.PrivacyGetAsync(),
        ["privacy.set/tor"] = client => client.PrivacySetAsync(new PrivacyPatch().Proxy("socks5://127.0.0.1:9050")),
        ["privacy.set/fast"] = client => client.PrivacySetAsync(new PrivacyPatch().FastMode(true)),
        ["privacy.set/off"] = client => client.PrivacySetAsync(new PrivacyPatch().Proxy(null).FastMode(false)),
        ["notify.get/ok"] = client => client.NotifyGetAsync(),
        ["notify.set/webhooks"] = client => client.NotifySetWebhooksAsync([
            Webhook.New() with { Url = "https://ntfy.sh/my-private-topic" },
            new Webhook("https://example.com/hook", "json", [new Header("Authorization", "Bearer abc123")], Priority.High, false)
            {
                ShowInstalled = false,
            },
        ]),
        ["notify.test/webhook"] = client => client.NotifyTestAsync(
            Webhook.New() with { Url = "https://ntfy.sh/my-private-topic", Format = "ntfy", Priority = Priority.High }),
        ["notify.test/command_failed"] = client => Assert.ThrowsAsync<EngineException>(() => client.NotifyTestAsync(
            new NotifyCommand("notify-send \"{label}\" \"{title}\"", Priority.Normal, true))),
        ["priority.set/ok"] = client => client.PrioritySetAsync(new TargetKey("steam", "440"), Priority.High),
        ["installed.set/ok"] = client => client.InstalledSetAsync(new TargetKey("git", "github.com/python/cpython"), "3.14.5"),
        ["installed.set/clear"] = client => client.InstalledSetAsync(new TargetKey("git", "github.com/python/cpython"), null),
        ["pending.list/ok"] = client => client.PendingListAsync(),
        ["pending.add/ok"] = client => client.PendingAddAsync("formula/wget", "homebrew", Priority.High, "1.25.0"),
        ["pending.remove/ok"] = client => client.PendingRemoveAsync(["5f1c0a9be27d4e83"]),
        ["pending.remove/all"] = client => client.PendingRemoveAsync(),
        ["pending.resolve/ok"] = client => client.PendingResolveAsync("5f1c0a9be27d4e83"),
        ["problems.list/ok"] = client => client.ProblemsListAsync(),
        ["digest.send/ok"] = client => client.DigestSendAsync(),
        ["digest.send/unreachable"] = client => client.DigestSendAsync(wait: true),
        ["config.init/created"] = client => client.ConfigInitAsync(),
        ["shutdown/ok"] = client => client.ShutdownAsync(),
        ["icon.get/found"] = client => client.IconGetAsync(new TargetKey("steam", "440")),
        ["app.release/found"] = client => client.AppReleaseAsync("app-macos-v0.12.0"),
    };

    [Theory]
    [MemberData(nameof(RequestCases))]
    public async Task ClientSendsTheFixtureRequest(string name)
    {
        var fixture = Fixtures.Get(name);
        var engine = new FakeEngine().Next(fixture.Op, fixture.Case);
        await using var connection = new EngineConnection(engine);

        await RequestsByFixture[name](new EngineClient(connection));

        var sent = Normalize(engine.Requests.Single());
        var expected = Normalize(fixture.Request);
        Assert.True(JsonNode.DeepEquals(expected, sent), $"sent {sent.ToJsonString()}\nexpected {expected.ToJsonString()}");
    }

    [Fact]
    public async Task SettingsPatchCanClearTheDigest()
    {
        var engine = new FakeEngine();
        await using var connection = new EngineConnection(engine);
        await new EngineClient(connection).SettingsSetAsync(new SettingsPatch().Digest(null), TestContext.Current.CancellationToken);

        var settings = engine.Requests.Single()["settings"]!.AsObject();
        Assert.True(settings.ContainsKey("digest_time"));
        Assert.Null(settings["digest_time"]);
    }

    [Fact]
    public async Task RemovingTheCommandSendsNull()
    {
        var engine = new FakeEngine().Next("notify.set", "remove_command");
        await using var connection = new EngineConnection(engine);
        var reply = await new EngineClient(connection).NotifySetCommandAsync(null, TestContext.Current.CancellationToken);

        var sent = engine.Requests.Single();
        Assert.True(sent.ContainsKey("command") && sent["command"] is null);
        Assert.False(sent.ContainsKey("webhooks"));
        Assert.Null(reply.Notify.Command);
    }

    [Fact]
    public void HeaderNamesKeepTheirSpelling()
    {
        var hook = Webhook.New() with { Url = "https://example.com", Headers = [new Header("X-Api_Key", "a")] };
        var header = NotifyJson.ToJson(hook)["headers"]![0]!.AsObject();
        Assert.Equal("X-Api_Key", header["name"]!.GetValue<string>());
    }

    [Fact]
    public void SendsAsIsNotSentBack()
    {
        // the engine refuses unknown keys in a WebhookInput
        var json = NotifyJson.ToJson(Webhook.New() with { Url = "https://ntfy.sh/topic", SendsAs = "ntfy" });
        Assert.False(json.ContainsKey("sends_as"));
        Assert.False(json.ContainsKey("format"));
    }

    /// <summary>Same as the engine's <c>settings.notify.webhooks</c> check</summary>
    [Theory]
    [InlineData("https://ntfy.sh/topic", true)]
    [InlineData("http://127.0.0.1:8787/x", true)]
    [InlineData(" HTTPS://example.com ", true)]
    [InlineData("", false)]
    [InlineData("fff", false)]
    [InlineData("ntfy.sh/topic", false)]
    [InlineData("https://", false)]
    [InlineData("ftp://example.com", false)]
    [InlineData("mailto:a@b.c", false)]
    public void WebhookUrlsNeedHttpAndAHost(string url, bool valid) => Assert.Equal(valid, Webhook.IsValidUrl(url));

    [Fact]
    public void EngineMessagesSplitIntoCodeSpans()
    {
        Assert.Equal(
            [("settings.notify.webhooks", true), (" entry needs an http(s) ", false), ("url", true)],
            CodeSpans.Split("`settings.notify.webhooks` entry needs an http(s) `url`"));
        Assert.Equal([("plain", false)], CodeSpans.Split("plain"));
        Assert.Equal([("a ", false), ("b", true), (" `c", false)], CodeSpans.Split("a `b` `c"));
    }

    private static JsonNode Normalize(JsonObject request)
    {
        static JsonNode? Sort(JsonNode? node) => node switch
        {
            JsonObject obj => new JsonObject(obj.OrderBy(p => p.Key, StringComparer.Ordinal)
                .Select(p => KeyValuePair.Create(p.Key, Sort(p.Value)))),
            JsonArray array => new JsonArray([.. array.Select(Sort)]),
            null => null,
            _ => node.DeepClone(),
        };
        var copy = request.DeepClone().AsObject();
        copy.Remove("id");
        return Sort(copy)!;
    }
}
