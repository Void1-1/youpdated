using System.Text.Json;
using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public class ConfigsTests
{
    private static readonly FakeConfig[] Three = [new("default"), new("games"), new("work", Encrypted: true, Locked: true)];

    private static Task Run(
        Func<ConfigsHarness, Task> test, FakeConfig[]? list = null, string defaultName = "default", bool on = true,
        Func<LocalState, LocalState>? setUp = null) => SingleThread.Run(async thread =>
    {
        await using var harness = new ConfigsHarness(thread, list ?? Three, defaultName, on, setUp);
        await test(harness);
    });

    private static Func<LocalState, LocalState> AllOpen => state => state
        .With(ConfigName.Parse("games")!, options => options with { OpensAtLaunch = true })
        .With(ConfigName.Parse("work")!, options => options with { OpensAtLaunch = true });

    public static TheoryData<string?, string?, string?> Names()
    {
        var data = new TheoryData<string?, string?, string?>();
        var path = Path.Combine(AppContext.BaseDirectory, "shared", "presentation-cases.json");
        foreach (var each in JsonNode.Parse(File.ReadAllText(path))!["config_name"]!.AsArray())
        {
            data.Add((string?)each!["typed"], (string?)each["name"], (string?)each["says"]);
        }
        return data;
    }

    [Theory]
    [MemberData(nameof(Names))]
    public void NamesMatchTheMacAndTheCommandLine(string? typed, string? name, string? says)
    {
        Assert.Equal(name, ConfigName.Parse(typed)?.Value);
        Assert.Equal(says, ConfigName.Parse(typed)?.Display);
    }

    [Fact]
    public void ANameComesFromAFileInTheConfigsFolder()
    {
        Assert.Equal("work", ConfigName.FromPath("/x/configs/work.yaml")?.Value);
        Assert.Null(ConfigName.FromPath("/x/youpdated.yaml"));
    }

    [Fact]
    public void TheEngineCommandTakesAConfig()
    {
        var files = FakeConfigs.Files("work");
        string[] expected = ["api", "serve", "--config", files.Config, "--state", files.History];
        Assert.Equal(expected, EngineCommand.Resolve("/app", _ => null, files).Arguments);
        Assert.Equal(["api", "serve"], EngineCommand.Resolve("/app", _ => null).Arguments);
        string? Overridden(string name) => name == EngineCommand.ConfigVariable ? "/dev.yaml" : null;
        Assert.Equal(["api", "serve", "--config", "/dev.yaml"], EngineCommand.Resolve("/app", Overridden, files).Arguments);
        Assert.False(EngineCommand.AllowsMultipleConfigs(Overridden));
        Assert.True(EngineCommand.AllowsMultipleConfigs(_ => null));
    }

    [Fact]
    public Task OffShowsOnlyTheDefault() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.Equal(["games"], harness.Names);
        Assert.True(harness.Configs.IsAvailable);
        Assert.Equal("Youpdated", harness.Configs.Title(harness["games"]));
        Assert.Equal(["games"], harness.Folder.Engines.Select(each => each.Name));
    }, defaultName: "games", on: false);

    [Fact]
    public Task OffFollowsANewDefault() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Folder.Default = "games";
        await harness.Configs.RefreshAsync();
        await harness.SettleAsync();
        Assert.Equal(["games"], harness.Names);
        Assert.Equal(["default", "games"], harness.Folder.Engines.Select(each => each.Name));
    }, on: false);

    [Fact]
    public Task TheDefaultOpensAndPlainConfigsCheckInTheBackground() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var configs = harness.Configs;
        Assert.Equal(["default", "games", "work"], harness.Names);
        Assert.Equal(["default"], harness.Tabs);
        Assert.True(harness["games"].IsRunning);
        Assert.False(harness["work"].IsRunning);
        Assert.True(configs.IsLocked(harness["work"]));
        Assert.True(configs.ChecksWhenClosed(harness["games"]));
        Assert.False(configs.ChecksWhenClosed(harness["work"]));
    });

    [Fact]
    public Task OpenAtLaunchFollowsTheOptions() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.Equal(["games"], harness.Tabs);
        Assert.Equal("games", harness.Configs.Selected.ConfigName.Value);
        Assert.True(harness["default"].IsRunning);
    }, setUp: state => state
        .With(ConfigName.Default, options => options with { OpensAtLaunch = false })
        .With(ConfigName.Parse("games")!, options => options with { OpensAtLaunch = true }));

    [Fact]
    public Task ClosingAnEncryptedTabLocksIt() => Run(async harness =>
    {
        harness.Credentials.Write("work-key", ConfigName.Parse("work")!);
        await harness.LaunchAsync();
        var work = harness["work"];
        Assert.True(work.IsReady);
        harness.Configs.Select(work);

        await harness.Configs.CloseTabAsync(work);

        Assert.False(work.IsRunning);
        Assert.True(harness.Configs.IsLocked(work));
        Assert.Empty(work.Inbox.Items);
        Assert.NotEqual(work, harness.Configs.Selected);
        Assert.Single(harness.Folder.For("work")[0].RequestsFor("shutdown"));

        harness.Folder.Configs[2] = new FakeConfig("work", true, true);
        harness.Configs.Select(work);
        await harness.SettleAsync();
        Assert.True(work.IsLocked);
    }, setUp: AllOpen);

    [Fact]
    public Task ClosingAPlainTabKeepsChecking() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.CloseTabAsync(harness["games"]);
        Assert.DoesNotContain("games", harness.Tabs);
        Assert.True(harness["games"].IsReady);
        await harness.Configs.SetChecksWhenClosedAsync(harness["games"], false);
        Assert.False(harness["games"].IsRunning);
    }, setUp: AllOpen);

    [Fact]
    public Task TheLastTabClosesTheWindow() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.CloseTabAsync(harness["default"]);
        Assert.Equal(1, harness.CloseWindowRequests);
        await harness.Configs.WindowClosedAsync();
        Assert.Empty(harness.Tabs);
        harness.Configs.WindowOpened();
        Assert.Equal(["default"], harness.Tabs);
    });

    [Fact]
    public Task StepsGoAroundTheTabs() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var configs = harness.Configs;
        configs.Select(harness["default"]);
        configs.Step(-1);
        Assert.Equal("work", configs.Selected.ConfigName.Value);
        configs.Step(1);
        Assert.Equal("default", configs.Selected.ConfigName.Value);
        await configs.CloseOthersAsync(harness["games"]);
        Assert.Equal(["games"], harness.Tabs);
    }, setUp: AllOpen);

    [Fact]
    public Task LockedConfigsAddNothingToTheCount() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.Equal(harness["default"].Unread + harness["games"].Unread, harness.Configs.Unread);
        Assert.True(harness.Configs.Unread > 0);
    });

    [Fact]
    public Task RenameMovesWhatTheAppKeeps() => Run(async harness =>
    {
        var games = ConfigName.Parse("games")!;
        harness.Credentials.Write("k", games);
        await harness.LaunchAsync();
        var model = harness["games"];
        harness.Configs.Move(model, 0);

        await harness.Configs.RenameAsync(model, "Play");
        await harness.SettleAsync();

        Assert.Equal(["play", "default", "work"], harness.Names);
        Assert.Same(model, harness["play"]);
        Assert.True(model.IsReady);
        Assert.Equal("k", harness.Credentials.Read(ConfigName.Parse("play")!));
        Assert.Null(harness.Credentials.Read(games));
        Assert.True(harness.LocalState.State.For(ConfigName.Parse("play")!).OpensAtLaunch);
        Assert.Equal(FakeConfigs.Files("play"), model.Target.Files);
        Assert.Equal("play", harness.Folder.Engines[^1].Name);
    }, setUp: AllOpen);

    [Theory]
    [InlineData("work")]
    [InlineData("Default")]
    [InlineData("my games")]
    public Task RenameNeedsAFreeName(string name) => Run(async harness =>
    {
        await harness.LaunchAsync();
        await Assert.ThrowsAsync<ConfigChangeException>(() => harness.Configs.RenameAsync(harness["games"], name));
        Assert.Empty(harness.Folder.Requests("configs.rename"));
    });

    [Fact]
    public Task AFailedRenameChangesNothing() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Folder.For("default")[0].Next("configs.rename", "history_busy");
        await Assert.ThrowsAsync<EngineException>(() => harness.Configs.RenameAsync(harness["games"], "play"));
        await harness.SettleAsync();
        Assert.True(harness["games"].IsReady);
    });

    [Fact]
    public Task RenameWithNoOtherEngineStartsOne() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.RenameAsync(harness["games"], "play");
        await harness.SettleAsync();
        Assert.Equal(["games", "default", "play"], harness.Folder.Engines.Select(each => each.Name));
        Assert.Equal("play", harness.Configs.Primary.ConfigName.Value);
    }, list: [new("games")], defaultName: "games");

    [Fact]
    public Task RemovingForgetsIt() => Run(async harness =>
    {
        harness.Credentials.Write("k", ConfigName.Parse("games")!);
        await harness.LaunchAsync();
        harness.Configs.Select(harness["games"]);
        await harness.Configs.RemoveAsync(harness["games"]);
        Assert.Equal(["default", "work"], harness.Names);
        Assert.Empty(harness.Credentials.Keys);
        Assert.DoesNotContain("games", harness.LocalState.State.Configs.Keys);
        Assert.Contains(harness.Configs.Selected, harness.Configs.Tabs);
    }, setUp: AllOpen);

    [Fact]
    public Task RemovingTheDefaultWithNoOtherEngineRunningLeavesItRemoved() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.RemoveAsync(harness["work"]);
        await harness.SettleAsync();
        Assert.Equal(["default"], harness.Names);
        Assert.Equal("default", harness.Configs.Primary.ConfigName.Value);
        Assert.Equal(["default"], harness.Tabs);
        Assert.True(harness["default"].IsLocked);
        Assert.Empty(harness.Folder.Requests("config.init"));
        Assert.Single(harness.Folder.For("work"));
    }, list: [new("default", Encrypted: true, Locked: true), new("work")], defaultName: "work");

    [Fact]
    public Task AMissingDefaultIsSaidWhenThereIsOneConfig() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.Equal("no config named gone", harness.Configs.Primary.EngineFailure);
        Assert.Equal(WindowState.EngineFailed, harness.Configs.Primary.WindowState);
        await harness.Configs.Primary.RetryEngineCommand.ExecuteAsync(null);
        Assert.Equal(WindowState.EngineFailed, harness.Configs.Primary.WindowState);
        harness.Folder.Default = "games";
        await harness.Configs.RefreshAsync();
        await ConfigsHarness.Until(() => harness.Configs.Primary.IsReady);
        Assert.Equal(["games"], harness.Names);
    }, defaultName: "gone", on: false);

    [Fact]
    public Task AMissingDefaultStillOpensTheOthers() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await ConfigsHarness.Until(() => harness.Configs.Primary.IsReady && harness["games"].IsReady);
        Assert.Equal("no config named gone", harness.Configs.DefaultError);
        Assert.Equal(["default", "games", "work"], harness.Names);
        Assert.Empty(harness.Folder.Requests("config.init"));
    }, defaultName: "gone");

    [Fact]
    public Task AMissingDefaultOpensAnotherWithNoneNamedDefault() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await ConfigsHarness.Until(() => harness.Configs.Primary.IsReady);
        Assert.Equal(["games"], harness.Names);
        Assert.Equal(["games"], harness.Tabs);
    }, list: [new("games")], defaultName: "gone");

    private static readonly YoupdatedLink Check = new YoupdatedLink.Check();

    [Fact]
    public Task ALinkGoesToTheConfigInFrontWhileTheDefaultIsClosed() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.False(harness["work"].IsRunning);
        await harness.Configs.HandleLinkAsync(Check);
        Assert.Equal("games", Assert.Single(harness.Folder.Requests("check")).Name);
        Assert.Empty(harness.Shown);
    }, list: [new("games"), new("work", Encrypted: true, Locked: true)], defaultName: "work", setUp: state => state
        .With(ConfigName.Parse("work")!, options => options with { OpensAtLaunch = false })
        .With(ConfigName.Parse("games")!, options => options with { OpensAtLaunch = true }));

    [Fact]
    public Task ALinkShowsALockedDefaultAndWaitsForItsPassphrase() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var work = harness["work"];
        var first = harness.Configs.HandleLinkAsync(Check);
        var second = harness.Configs.HandleLinkAsync(Check);
        await ConfigsHarness.Until(() => harness.Shown.Count == 2);
        Assert.All(harness.Shown, shown => Assert.Same(work, shown));
        Assert.False(second.IsCompleted);
        work.Unlock.Passphrase = "secret";
        Assert.True(await work.Unlock.UnlockAsync());
        await Task.WhenAll(first, second);
        Assert.Single(harness.Folder.Requests("check"));
    }, list: [new("work", Encrypted: true, Locked: true)], defaultName: "work");

    [Fact]
    public Task ALinkIsDroppedWhenItsConfigIsClosed() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var link = harness.Configs.HandleLinkAsync(Check);
        await ConfigsHarness.Until(() => harness.Shown.Count == 1);
        await harness.Configs.WindowClosedAsync();
        await link;
        Assert.Empty(harness.Folder.Requests("check"));
    }, list: [new("work", Encrypted: true, Locked: true)], defaultName: "work");

    private const string Snoozed = "i_2b9e5d7f0c1a3e44";

    private static void AnswerWithSnooze(FakeEngine engine) => engine.Always("inbox.list", _ =>
    {
        var reply = (JsonObject)Fixtures.Get("inbox.list/ok").Reply.DeepClone();
        reply["items"]!.AsArray().First(item => (string?)item!["id"] == Snoozed)!["snoozed_until"] = "2026-10-29T10:00:00Z";
        return FakeEngine.Reply(reply);
    });

    [Fact]
    public Task ASnoozeEndsWhileItsConfigIsClosed() => Run(async harness =>
    {
        harness.Folder.Launched = (_, engine) => AnswerWithSnooze(engine);
        await harness.LaunchAsync();
        var games = harness["games"];
        await harness.Configs.SetChecksWhenClosedAsync(games, false);
        Assert.False(games.IsRunning);
        harness.Time.Advance(TimeSpan.FromHours(1));
        bool Shown() => harness.Notifications.Shown.Any(request => request.Config.Value == "games");
        await ConfigsHarness.Until(() => Shown() && !games.IsRunning);
        var again = Assert.Single(harness.Notifications.Shown, request => request.Config.Value == "games");
        Assert.Equal(Snoozed, again.Items.Single().Id);
    });

    [Fact]
    public Task ALockedConfigsSnoozeWaitsForItsPassphrase() => Run(async harness =>
    {
        harness.Folder.Launched = (_, engine) => AnswerWithSnooze(engine);
        harness.Credentials.Write("work-key", ConfigName.Parse("work")!);
        await harness.LaunchAsync();
        var work = harness["work"];
        Assert.True(work.IsReady);
        await harness.Configs.CloseTabAsync(work);
        harness.Folder.Configs[2] = new FakeConfig("work", true, true);
        harness.Time.Advance(TimeSpan.FromHours(1));
        await Task.Delay(50);
        bool Shown() => harness.Notifications.Shown.Any(request => request.Config.Value == "work");
        Assert.False(work.IsRunning);
        Assert.False(Shown());

        harness.Configs.Select(work);
        await ConfigsHarness.Until(() => work.IsLocked);
        Assert.False(Shown());
        work.Unlock.Passphrase = "secret";
        Assert.True(await work.Unlock.UnlockAsync());
        Assert.True(Shown());
    }, setUp: AllOpen);

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public Task ShowIconsLeavesContributorPicturesAloneOnlyWithMultipleConfigs(bool on) => Run(async harness =>
    {
        await harness.LaunchAsync();
        var settings = harness["default"].Settings;
        settings.ShowIcons = !settings.ShowIcons;
        await settings.PendingSave;
        var sent = Assert.Single(harness.Folder.Requests("settings.set")).Request["settings"]!.AsObject();
        Assert.Equal(on, sent.ContainsKey("contributor_icons"));
    }, on: on);

    [Fact]
    public Task WakingALockedConfigIsNotItLocking() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var work = harness["work"];
        var asked = new List<bool>();
        work.UnlockNeeded += asked.Add;
        await ConfigsViewModel.WakeAsync(work);
        work.Unlock.Passphrase = "secret";
        Assert.True(await work.Unlock.UnlockAsync());
        await work.LockAsync();
        Assert.Equal([false, true], asked);
    });

    [Fact]
    public Task AConfigRemovedOnTheCommandLineCloses() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var games = harness["games"];
        harness.Folder.Configs.RemoveAt(1);
        await harness.Configs.RefreshAsync();
        Assert.Equal(["default", "work"], harness.Names);
        Assert.False(games.IsRunning);
    }, setUp: AllOpen);

    [Fact]
    public Task CreateMakesAConfigInATab() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var model = await harness.Configs.CreateAsync("Home");
        Assert.Equal("home", model.ConfigName.Value);
        Assert.Contains("home", harness.Tabs);
        Assert.Equal(4, harness.Configs.Models.Count);
        Assert.False(harness.Folder.For("home")[0].RequestsFor("config.init").Single()["self_watch"]!.GetValue<bool>());
    });

    [Fact]
    public Task CreateEncryptsAndRemembers() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.CreateAsync("home", "secret", remember: true);
        Assert.Equal("home-key", harness.Credentials.Read(ConfigName.Parse("home")!));
        Assert.True(harness.Configs.IsEncrypted(harness["home"]));
    });

    [Fact]
    public Task MergeStopsTheSourcesAndKeepsTheirKeys() => Run(async harness =>
    {
        harness.Credentials.Write("work-key", ConfigName.Parse("work")!);
        await harness.LaunchAsync();
        await ConfigsHarness.Until(() => harness["work"].UnlockedKey is not null);
        var sources = new[] { harness.Configs.SourceFor(harness["work"])!, harness.Configs.SourceFor(harness["games"])! };
        var merged = await harness.Configs.MergeAsync(sources, harness["default"], delete: true, allowPlaintext: true);

        Assert.All(merged, each => Assert.True(each.Deleted));
        Assert.Equal(["default"], harness.Names);
        var (name, request) = Assert.Single(harness.Folder.Requests("configs.merge"));
        Assert.Equal("default", name);
        Assert.Equal("work-key", request["from"]![0]!["key"]!.GetValue<string>());
        Assert.Null(request["from"]![1]!["key"]);
        Assert.True(request["allow_plaintext"]!.GetValue<bool>());
        Assert.Empty(harness.Credentials.Keys);
    }, setUp: AllOpen);

    [Fact]
    public Task MergeNeedsBothUnlocked() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.Null(harness.Configs.SourceFor(harness["work"]));
        Assert.Equal("typed", harness.Configs.SourceFor(harness["work"], "typed")!.Passphrase);
        await Assert.ThrowsAsync<ConfigChangeException>(
            () => ConfigsViewModel.PreviewMergeAsync([harness.Configs.SourceFor(harness["games"])!], harness["work"]));
    });

    [Fact]
    public Task TurningItOffKeepsOnlyTheDefault() => Run(async harness =>
    {
        await harness.LaunchAsync();
        var games = harness["games"];
        Assert.Equal(2, harness.Configs.OtherTabs.Count);
        await harness.Configs.TurnOffAsync();
        Assert.Equal(["default"], harness.Names);
        Assert.False(games.IsRunning);
        Assert.False(harness.LocalState.State.UsesMultipleConfigs);
        Assert.Equal(3, harness.Folder.Configs.Count);
        await harness.Configs.TurnOnAsync();
        Assert.Equal(["default", "games", "work"], harness.Names);
    }, setUp: AllOpen);

    [Fact]
    public Task TheCombinedViewRunsOnlyPlainConfigs() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.False(harness["games"].IsRunning);
        harness.Configs.Combine();
        await harness.SettleAsync();
        Assert.True(harness["games"].IsReady);
        Assert.False(harness["work"].IsRunning);
        Assert.Equal(["default", "games"], harness.Configs.Shown.Select(model => model.ConfigName.Value));
        Assert.Equal([harness["work"]], harness.Configs.LockedConfigs);
        harness.Configs.Select(harness["default"]);
        await ConfigsHarness.Until(() => !harness["games"].IsRunning);
    }, setUp: state => state.With(ConfigName.Parse("games")!, options => options with { ChecksWhenClosed = false }));

    [Fact]
    public Task TheCombinedFeedHasEveryConfigsCards() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Configs.Combine();
        var (first, second) = (harness["default"], harness["games"]);
        var feed = CombinedFeed.Of(harness.Configs.Shown);
        Assert.Equal(first.Feed.Cards.Count() + second.Feed.Cards.Count(), feed.Sections.Sum(section => section.Count));
        Assert.Equal(first.Feed.Sections.Select(section => section.Key), feed.Sections.Select(section => section.Key));
        Assert.Equal(first.Unread + second.Unread, feed.Heading!.Unread);
        Assert.Equal(2, feed.Sections.SelectMany(section => section).Select(card => card.App).Distinct().Count());

        harness.Configs.Preferences.GroupsCombinedByConfig = true;
        var grouped = CombinedFeed.Of(harness.Configs.Shown, byConfig: true);
        Assert.Equal(["Default", "Games"], grouped.Sections.Where(section => section.Key.Kind == FeedSectionKind.Config).Select(section => section.Key.Value));

        var following = CombinedFollowing.Of(harness.Configs.Shown);
        Assert.Equal(2, following.Starred.Count);
        Assert.Equal(following.Groups.Select(group => group.Label).Distinct(), following.Groups.Select(group => group.Label));

        await first.Feed.ExpandAsync(first.Feed.Cards.First());
        await second.Feed.ExpandAsync(second.Feed.Cards.First());
        Assert.Null(first.Feed.Expanded);
    });

    [Fact]
    public Task TheCombinedViewCanBeHidden() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Configs.Combine();
        harness.Configs.Preferences.ShowsCombined = false;
        Assert.False(harness.Configs.IsCombined);
        harness.Configs.Combine();
        Assert.False(harness.Configs.IsCombined);
    });

    [Fact]
    public Task ANewDefaultMovesTheStar() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness.Configs.MakeDefaultAsync(ConfigName.Parse("games")!);
        Assert.Same(harness["games"], harness.Configs.Primary);
        Assert.True(harness["games"].IsDefault);
        Assert.False(harness["default"].IsDefault);
        Assert.Equal("Games", harness.Configs.DefaultTitle);
    });

    [Fact]
    public Task NotificationsSayWhichConfig() => Run(async harness =>
    {
        await harness.LaunchAsync();
        await harness["games"].CheckAsync();
        Assert.NotEmpty(harness.Notifications.Shown);
        Assert.All(harness.Notifications.Shown, request => Assert.Equal("games", request.Config.Value));
    });

    [Fact]
    public Task ANotificationsButtonsWorkWhileItsConfigIsClosed() => Run(async harness =>
    {
        await harness.LaunchAsync();
        Assert.False(harness["games"].IsRunning);
        await harness.Configs.RespondAsync(NotificationAction.MarkRead, ["1"], ConfigName.Parse("games")!);
        Assert.Single(harness.Folder.Requests("inbox.mark"));
        Assert.False(harness["games"].IsRunning);
        await harness.Configs.RespondAsync(NotificationAction.MarkRead, ["1"], ConfigName.Parse("work")!);
        Assert.Equal([harness["work"]], harness.Shown);
    }, setUp: state => state.With(ConfigName.Parse("games")!, options => options with { ChecksWhenClosed = false }));

    [Fact]
    public Task SettingsAreForTheWholeApp() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness["default"].Feed.View = harness["default"].Feed.View with { Density = Density.Compact };
        harness["default"].Settings.LockIdleMinutes = 60;
        Assert.Equal(Density.Compact, harness["games"].Feed.View.Density);
        Assert.Equal(60, harness["games"].Settings.LockIdleMinutes);
    });

    [Fact]
    public Task DigestTimesArePerConfig() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness["games"].Scheduler.Configure(TimeSpan.FromHours(6), new TimeOnly(18, 0));
        Assert.NotNull(harness.LocalState.State.For(ConfigName.Parse("games")!).LastDigestAt);
        Assert.Null(harness.LocalState.State.For(ConfigName.Default).LastDigestAt);
    });

    [Fact]
    public Task APauseIsForEveryConfig() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Configs.Pause(scheduler => scheduler.PauseUntilResumed());
        Assert.Equal(TrayState.Paused, harness.Configs.TrayState);
        harness.Configs.Pause(scheduler => scheduler.Resume());
        Assert.All(harness.Configs.Models, model => Assert.False(model.Scheduler.IsPaused));
        Assert.NotNull(harness["games"].Scheduler.NextCheck);
    });

    [Fact]
    public Task AnOlderEngineHasOneConfig() => Run(async harness =>
    {
        harness.Folder.Launched = (_, engine) => engine.Always("hello", _ =>
        {
            var hello = (JsonObject)Fixtures.Get("hello/ok").Reply.DeepClone();
            hello["ops"] = new JsonArray([.. hello["ops"]!.AsArray().Select(op => (string)op!).Where(op => !op.StartsWith("configs.")).Select(op => (JsonNode)op)]);
            return FakeEngine.Reply(hello);
        });
        await harness.Configs.LaunchAsync();
        await ConfigsHarness.Until(() => harness.Configs.Primary.IsReady);
        Assert.False(harness.Configs.IsAvailable);
        Assert.Single(harness.Configs.Models);
    });

    [Fact]
    public Task ClosingATabWhileItsEngineStartsEndsTheEngine() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Folder.Held.Add("hello");
        var games = harness["games"];
        harness.Configs.Select(games);
        await ConfigsHarness.Until(() => harness.Folder.For("games").Count == 1);
        await harness.Configs.CloseTabAsync(games);
        Assert.False(games.IsRunning);
        Assert.True(harness.Folder.For("games")[0].Exited.IsCompleted);

        harness.Folder.Held.Clear();
        harness.Configs.Select(games);
        await ConfigsHarness.Until(() => games.IsReady);
    }, setUp: state => state.With(ConfigName.Parse("games")!, options => options with { ChecksWhenClosed = false }));

    [Fact]
    public Task RemovingTheAppForgetsEveryKey() => Run(async harness =>
    {
        await harness.LaunchAsync();
        harness.Credentials.Write("a", ConfigName.Default);
        harness.Credentials.Write("b", ConfigName.Parse("work")!);
        Assert.True(await harness.Configs.RemoveFromThisPcAsync(alsoData: true));
        Assert.Empty(harness.Credentials.Keys);
        Assert.All(harness.Configs.Models, model => Assert.False(model.IsRunning));
        Assert.True(harness.DataRemover.Removed);
    });

    [Fact]
    public void TheOptionsRoundTrip()
    {
        var path = Path.Combine(Path.GetTempPath(), $"youpdated-configs-{Guid.NewGuid():N}.json");
        try
        {
            var file = new LocalStateFile(path);
            Assert.True(file.Load().ShowsCombined);
            file.Save(new LocalState { ConfigOrder = ["b"], TabDetail = TabDetail.Count, ShowsCombined = false }
                .With(ConfigName.Parse("my_games")!, options => options with { ChecksWhenClosed = false }));
            var state = file.Load();
            Assert.False(state.For(ConfigName.Parse("my_games")!).ChecksWhenClosed);
            Assert.Equal(["b"], state.ConfigOrder);
            Assert.Equal(TabDetail.Count, state.TabDetail);
            Assert.False(state.ShowsCombined);
            File.WriteAllText(path, "{\"set_up\": true}");
            Assert.True(file.Load() is { SetUp: true, ShowsCombined: true, Configs.Count: 0, ConfigOrder.Count: 0 });
        }
        finally
        {
            File.Delete(path);
        }
    }
}
