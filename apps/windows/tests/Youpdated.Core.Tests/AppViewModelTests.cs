using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public class AppViewModelTests
{
    private static CancellationToken Token => TestContext.Current.CancellationToken;

    private static JsonObject FixtureReply(string name, Action<JsonObject> change)
    {
        var reply = (JsonObject)Fixtures.Get(name).Reply.DeepClone();
        change(reply);
        return reply;
    }

    [Fact]
    public async Task LaunchLoadsEverythingAndStartsTheSchedule()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        var app = test.App;
        Assert.True(app.IsReady);
        Assert.Equal(1, test.UrlScheme.Registered);
        Assert.Equal(4, app.Unread);
        Assert.Equal([FeedSectionKind.Today, FeedSectionKind.Earlier], app.Feed.Sections.Select(s => s.Key.Kind));
        Assert.Equal(["Some Channel", "NASA"], app.Feed.Upcoming.Select(item => item.Display));
        Assert.Equal(WindowState.Feed, app.WindowState);
        Assert.Equal(6, app.Sources.Targets.Count);
        Assert.True(app.Sources.Targets[0].Starred);
        Assert.Equal(2, app.Problems.Problems.Count);
        Assert.Equal(TrayState.Problems, app.TrayState);
        Assert.Equal(AppViewModel.TrayItems, app.RecentUnread.Count);
        Assert.Equal("1.0.0", app.Settings.EngineVersion);
        // status/ok: last checked 08:00:06
        Assert.Equal(new DateTimeOffset(2026, 10, 29, 14, 0, 6, TimeSpan.Zero), app.Scheduler.NextCheck);
        Assert.True(test.Startup.IsEnabled);
        Assert.True(test.LocalState.State.SetUp);
    }

    [Fact]
    public async Task TheInboxLoadsEvenWhenUpcomingFails()
    {
        await using var test = new TestApp();
        await test.StartAsync();
        var app = test.App;
        Assert.Equal(2, app.Inbox.Upcoming.Count);
        test.Engine
            .Then("inbox.list", _ => FakeEngine.Reply(FixtureReply("inbox.list/ok", reply => reply["items"] = new JsonArray())))
            .Then("upcoming.list", _ => FakeEngine.Error("internal", "boom"));

        await app.Inbox.RefreshAsync(Token);

        Assert.Empty(app.Inbox.Items);
        Assert.Equal(2, app.Inbox.Upcoming.Count);
        Assert.Equal("boom", app.Inbox.Error);
    }

    [Fact]
    public async Task TheSelfWatchReleaseIsAnUpdate()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        var update = test.App.AvailableUpdate!;
        Assert.Equal(new Version(1, 1, 0), update.Version);
        Assert.Equal("1.1", update.DisplayVersion);
        Assert.Equal(
            "https://github.com/Void1-1/youpdated/releases/download/app-windows-v1.1.0/Youpdated-1.1.0-Windows-x64.zip",
            update.DownloadUrl.ToString());
    }

    [Fact]
    public async Task FirstLaunchCreatesTheAppsConfig()
    {
        var engine = new FakeEngine().Next("status", "first_launch");
        await using var test = new TestApp(engine);
        await test.StartAsync();

        var init = Assert.Single(engine.RequestsFor("config.init"));
        Assert.Null(init["self_watch"]);
        Assert.True(test.App.IsReady);
        Assert.Equal(0, test.SelfWatchOffers);
    }

    [Fact]
    public async Task AnExistingConfigIsOfferedTheSelfWatchOnce()
    {
        var engine = new FakeEngine().Then("status", _ => FakeEngine.Reply(FixtureReply("status/ok", r => r["self_watch"] = "absent")));
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.Equal(1, test.SelfWatchOffers);

        await test.App.AnswerSelfWatchOfferAsync(watch: false);

        var set = engine.RequestsFor("settings.set").Single();
        Assert.True(set["settings"]!["self_watch_declined"]!.GetValue<bool>());
    }

    [Fact]
    public async Task PrivacyIsReadAtStartAndAProxyThatFailsIsExplained()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;
        Assert.True(settings.CanEditPrivacy);
        Assert.Equal(ProxyChoice.None, settings.ProxyChoice);
        Assert.Equal("0.5-3 s", settings.GapText);
        var problems = test.App.Problems.Problems.Count;

        engine.Next("privacy.set", "unreachable");
        await settings.ChooseProxyAsync(ProxyChoice.Tor);
        Assert.Contains("cannot reach the proxy", settings.PrivacyError);
        Assert.Equal(ProxyChoice.None, settings.ProxyChoice);
        Assert.Equal(problems, test.App.Problems.Problems.Count);

        engine.Next("privacy.set", "tor");
        await settings.ChooseProxyAsync(ProxyChoice.Tor);
        Assert.Null(settings.PrivacyError);
        Assert.Equal(ProxyChoice.Tor, settings.ProxyChoice);
        Assert.Equal("socks5://127.0.0.1:9050", engine.RequestsFor("privacy.set").Last()["proxy"]!.GetValue<string>());
    }

    [Fact]
    public async Task FastModeShowsTheGapAndRequestsItUses()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;
        Assert.Equal("4", settings.ConcurrencyText);

        engine.Next("privacy.set", "fast");
        await settings.SetFastModeAsync(true);
        Assert.Equal("0-0.04 s", settings.GapText);
        Assert.Equal("64", settings.ConcurrencyText);
    }

    [Fact]
    public async Task AnEngineThatWontStartIsShownInsteadOfASpinner()
    {
        var engine = new FakeEngine();
        var missing = true;
        await using var test = new TestApp(engine,
            () => missing ? throw new EngineStartException("The Youpdated engine is missing from C:\\Youpdated\\youpdated-engine.exe.") : engine);

        await test.App.StartAsync(TestContext.Current.CancellationToken);
        Assert.Equal(WindowState.EngineFailed, test.App.WindowState);
        Assert.Contains("is missing from", test.App.EngineFailure);

        missing = false;
        await test.App.RetryEngineCommand.ExecuteAsync(null);
        await test.App.Ready.WaitAsync(TimeSpan.FromSeconds(5), TestContext.Current.CancellationToken);
        Assert.Null(test.App.EngineFailure);
        Assert.NotEqual(WindowState.EngineFailed, test.App.WindowState);
        Assert.NotEqual(WindowState.Starting, test.App.WindowState);
    }

    [Fact]
    public async Task WebhooksAreReadForSettingsAndSavedOrExplained()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;
        Assert.True(settings.CanEditNotify);
        // only once Settings asks
        Assert.Null(settings.Notify);
        Assert.Empty(engine.RequestsFor("notify.get"));
        await settings.LoadNotifyAsync(TestContext.Current.CancellationToken);
        // the ntfy topic is on Automatic
        Assert.Equal([null, "discord"], settings.Notify!.Webhooks.Select(h => h.Format));
        Assert.Equal(["ntfy", "discord"], settings.Notify!.Webhooks.Select(h => h.SendsAs));

        engine.Next("notify.set", "webhooks");
        Assert.Null(await settings.SaveWebhookAsync(null, Webhook.New() with { Url = "https://example.com/hook" }));
        var sent = engine.RequestsFor("notify.set").Last();
        Assert.Equal(3, sent["webhooks"]!.AsArray().Count);
        Assert.False(sent.ContainsKey("command"));
        Assert.Equal("Bearer abc123", settings.Notify!.Webhooks[1].Headers.Single().Value);

        engine.Next("notify.set", "bad_url");
        var refused = await settings.SaveWebhookAsync(0, Webhook.New() with { Url = "ntfy.sh/topic" });
        Assert.Contains("http(s)", refused);
        Assert.Equal(2, settings.Notify!.Webhooks.Count);

        engine.Next("notify.set", "remove_command");
        await settings.RemoveCommandAsync();
        Assert.Null(settings.NotifyError);
        Assert.Null(settings.Notify!.Command);

        engine.Next("notify.test", "command_failed");
        var failed = await settings.TestCommandAsync(new NotifyCommand("notify-send", Priority.Normal, true));
        Assert.Contains("exit 1", failed);
        Assert.Null(await settings.TestWebhookAsync(Webhook.New() with { Url = "https://ntfy.sh/my-private-topic" }));
    }

    [Fact]
    public async Task ACustomProxyThatFailsKeepsWhatWasTyped()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;

        await settings.ChooseProxyAsync(ProxyChoice.Custom);
        Assert.Empty(engine.RequestsFor("privacy.set"));
        Assert.False(settings.CanUseAddress);
        settings.ProxyAddress = " socks5://10.0.0.2:1080 ";
        engine.Next("privacy.set", "unreachable");
        await settings.UseProxyAddressAsync();

        Assert.Equal("socks5://10.0.0.2:1080", engine.RequestsFor("privacy.set").Single()["proxy"]!.GetValue<string>());
        Assert.Equal(ProxyChoice.Custom, settings.ProxyChoice);
        Assert.Equal(" socks5://10.0.0.2:1080 ", settings.ProxyAddress);
        Assert.NotNull(settings.PrivacyError);
    }

    [Fact]
    public async Task AnUnconfirmedUserAgentStopsChecksUntilConfirmed()
    {
        var engine = new FakeEngine().Next("status", "named_user_agent").Next("privacy.set", "confirm_user_agent");
        await using var test = new TestApp(engine);
        var asked = 0;
        test.App.UserAgentConfirmationNeeded += () => asked++;
        await test.StartAsync();

        Assert.True(test.App.NeedsUserAgentConfirmation);
        Assert.Equal(1, asked);
        Assert.Null(test.App.Scheduler.NextCheck);

        Assert.Null(await test.App.ConfirmUserAgentAsync());
        Assert.True(engine.RequestsFor("privacy.set").Single()["confirm_user_agent"]!.GetValue<bool>());
        Assert.False(test.App.NeedsUserAgentConfirmation);
        Assert.NotNull(test.App.Scheduler.NextCheck);
    }

    [Fact]
    public async Task ARefusedCheckWaitsForTheConfirmation()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var problems = test.App.Problems.Problems.Count;

        engine.Next("check", "user_agent_unconfirmed").Next("status", "named_user_agent");
        Assert.False(await test.App.CheckAsync());
        Assert.True(test.App.NeedsUserAgentConfirmation);
        Assert.Null(test.App.Scheduler.NextCheck);
        Assert.Equal(problems, test.App.Problems.Problems.Count);
    }

    [Fact]
    public async Task AProxyThatNeedsTheUserAgentConfirmedAsksFirst()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;
        var answer = false;
        settings.AskToConfirmUserAgent = () => Task.FromResult(answer);

        engine.Next("privacy.set", "user_agent_unconfirmed");
        await settings.ChooseProxyAsync(ProxyChoice.Tor);
        Assert.Single(engine.RequestsFor("privacy.set"));
        Assert.Equal(ProxyChoice.None, settings.ProxyChoice);
        Assert.Null(settings.PrivacyError);

        answer = true;
        engine.Next("privacy.set", "user_agent_unconfirmed").Next("privacy.set", "tor");
        await settings.ChooseProxyAsync(ProxyChoice.Tor);
        var confirmed = engine.RequestsFor("privacy.set").Last();
        Assert.True(confirmed["confirm_user_agent"]!.GetValue<bool>());
        Assert.Equal("socks5://127.0.0.1:9050", confirmed["proxy"]!.GetValue<string>());
        Assert.Equal(ProxyChoice.Tor, settings.ProxyChoice);
        Assert.Null(settings.PrivacyError);
    }

    [Fact]
    public async Task HiddenSelfWatchSuggestionsAreNotOfferedAndAreRemembered()
    {
        var engine = new FakeEngine().Then("status", _ => FakeEngine.Reply(FixtureReply("status/ok", r => r["self_watch"] = "absent")));
        await using var test = new TestApp(engine);
        test.App.Settings.HideSelfWatchSuggestions = true;
        await test.StartAsync();

        Assert.Equal(0, test.SelfWatchOffers);
        Assert.True(test.LocalState.Load().HideSelfWatchSuggestions);
        Assert.False(test.App.Settings.OffersWatchSelf);
        // nothing is declined for the CLI
        Assert.Empty(engine.RequestsFor("settings.set"));
    }

    [Fact]
    public async Task ALockedSetupAsksForThePassphrase()
    {
        var engine = new FakeEngine().Next("status", "locked");
        await using var test = new TestApp(engine);
        await test.StartAsync();

        Assert.Equal(1, test.UnlockNeeded);
        Assert.True(test.App.IsLocked);
        Assert.False(test.App.IsReady);
        Assert.Equal(TrayState.Locked, test.App.TrayState);
        Assert.Empty(engine.RequestsFor("check"));

        engine.Next("unlock", "wrong_passphrase");
        test.App.Unlock.Passphrase = "wrong";
        Assert.False(await test.App.Unlock.UnlockAsync());
        Assert.Contains("wrong passphrase", test.App.Unlock.Error);

        test.App.Unlock.Passphrase = "correct horse";
        Assert.False(test.App.Unlock.Remember);
        Assert.True(await test.App.Unlock.UnlockAsync());
        Assert.True(test.App.IsReady);
        Assert.Null(test.Credentials.Stored);
    }

    private const string Key = "3q2+7wABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhs=";

    [Fact]
    public async Task EncryptingFromSettingsRemembersTheKeyWhenAsked()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.True(test.App.Settings.CanEncrypt);
        Assert.True(test.App.Settings.ShowsEncryption);
        Assert.False(test.App.Settings.NeedsEncryptionExtra);

        Assert.Equal(EncryptionResult.Done, (await test.App.EncryptAsync("correct horse", remember: true)).Result);
        Assert.Equal("correct horse", engine.RequestsFor("encryption.enable").Single()["passphrase"]!.GetValue<string>());
        Assert.Equal(Key, test.Credentials.Stored);
        Assert.True(test.App.Settings.Remember);

        Assert.Equal(EncryptionResult.Done, (await test.App.EncryptAsync("correct horse", remember: false)).Result);
        Assert.Null(test.Credentials.Stored);
        Assert.False(test.App.Settings.Remember);
    }

    [Fact]
    public async Task AnEngineWithoutCryptographyOffersTheExtraInstead()
    {
        var engine = new FakeEngine().Always("hello", _ => [FixtureReply("hello/ok", hello => hello["encryption"] = false)]);
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.False(test.App.Settings.CanEncrypt);
        Assert.False(test.App.Settings.ShowsEncryption);
        Assert.True(test.App.Settings.NeedsEncryptionExtra);
    }

    [Fact]
    public async Task ChangingThePassphraseReplacesOnlyARememberedKey()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        test.Credentials.Stored = "an old key";

        Assert.Equal(EncryptionResult.Done, (await test.App.ChangePassphraseAsync("correct horse", "battery staple")).Result);
        var request = engine.RequestsFor("encryption.change").Single();
        Assert.Equal("correct horse", request["passphrase"]!.GetValue<string>());
        Assert.Equal("battery staple", request["new_passphrase"]!.GetValue<string>());
        Assert.Equal(Key, test.Credentials.Stored);

        test.Credentials.Stored = null;
        Assert.Equal(EncryptionResult.Done, (await test.App.ChangePassphraseAsync("battery staple", "another")).Result);
        Assert.Null(test.Credentials.Stored);
    }

    [Fact]
    public async Task AWrongCurrentPassphraseChangesNothing()
    {
        var engine = new FakeEngine().Next("encryption.change", "wrong_passphrase");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        test.Credentials.Stored = "an old key";

        Assert.Equal(EncryptionResult.WrongPassphrase, (await test.App.ChangePassphraseAsync("wrong", "new")).Result);
        Assert.Equal("an old key", test.Credentials.Stored);
        Assert.False(test.App.IsLocked);
    }

    [Fact]
    public async Task TurningEncryptionOffForgetsTheKey()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        test.Credentials.Stored = Key;

        Assert.Equal(EncryptionResult.Done, (await test.App.DecryptAsync("correct horse")).Result);
        Assert.Null(test.Credentials.Stored);
        Assert.False(test.App.Settings.Remember);
    }

    [Fact]
    public async Task EncryptionWaitsForARunningCheck()
    {
        var engine = new FakeEngine().Next("encryption.disable", "busy");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        test.Credentials.Stored = Key;

        Assert.Equal(EncryptionResult.Busy, (await test.App.DecryptAsync("correct horse")).Result);
        Assert.Equal(Key, test.Credentials.Stored);
    }

    [Fact]
    public async Task AnAddLinkWhileLockedOnlyShowsTheWindow()
    {
        var engine = new FakeEngine().Next("status", "locked");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var added = 0;
        test.App.AddRequested += _ => added++;

        await test.App.HandleLinkAsync(new YoupdatedLink.Add("python/cpython"));
        Assert.Equal(0, added);
        Assert.Empty(engine.RequestsFor("targets.preview"));
    }

    [Fact]
    public async Task RememberStoresTheKeyNotThePassphrase()
    {
        var engine = new FakeEngine().Next("status", "locked");
        await using var test = new TestApp(engine);
        await test.StartAsync();

        test.App.Unlock.Passphrase = "correct horse";
        test.App.Unlock.Remember = true;
        await test.App.Unlock.UnlockAsync();

        Assert.Equal(Key, test.Credentials.Stored);
        Assert.True(test.App.Settings.Remember);
        Assert.Single(engine.RequestsFor("key.get"));
    }

    [Fact]
    public async Task AStoredKeyUnlocksWithoutAsking()
    {
        var engine = new FakeEngine().Next("status", "locked");
        await using var test = new TestApp(engine);
        test.Credentials.Stored = Key;
        await test.StartAsync();

        Assert.Equal(0, test.UnlockNeeded);
        Assert.True(test.App.IsReady);
        var unlock = engine.RequestsFor("unlock").Single();
        Assert.Equal(Key, unlock["key"]!.GetValue<string>());
        Assert.Null(unlock["passphrase"]);
    }

    [Fact]
    public async Task AStaleStoredKeyIsForgottenAndRememberIsOfferedAgain()
    {
        var engine = new FakeEngine().Next("status", "locked").Next("unlock", "stale_key");
        await using var test = new TestApp(engine);
        test.Credentials.Stored = Key;
        await test.StartAsync();

        Assert.Equal(1, test.UnlockNeeded);
        Assert.Null(test.Credentials.Stored);
        Assert.True(test.App.Unlock.Remember);
        Assert.False(test.App.Settings.Remember);
    }

    [Fact]
    public async Task AStaleKeyFromACheckAsksForThePassphrase()
    {
        await using var test = await EncryptedAsync();
        test.Engine.Then("check", _ => FakeEngine.Answer(Fixtures.Get("_errors/stale_key"))).Next("status", "locked");

        Assert.False(await test.App.CheckAsync());
        Assert.Null(test.Credentials.Stored);
        Assert.True(test.App.Unlock.Remember);
        Assert.Equal(1, test.UnlockNeeded);
    }

    /// <summary>Encrypted, and unlocked with the stored key at launch</summary>
    private static async Task<TestApp> EncryptedAsync()
    {
        var engine = new FakeEngine()
            .Next("status", "locked")
            .Always("status", _ => FakeEngine.Reply(FixtureReply("status/ok", r =>
                r["encrypted"] = new JsonObject { ["config"] = true, ["history"] = true })));
        var test = new TestApp(engine);
        test.Credentials.Stored = Key;
        await test.StartAsync();
        return test;
    }

    [Fact]
    public async Task LockHidesEverythingAndHasTheEngineForget()
    {
        await using var test = await EncryptedAsync();
        var app = test.App;
        Assert.True(app.IsReady);
        Assert.True(app.CanLock);
        Assert.NotEmpty(app.Inbox.Items);
        Assert.NotEmpty(app.Sources.Targets);

        test.Engine.Next("status", "locked");
        await app.LockAsync();

        Assert.Single(test.Engine.RequestsFor("lock"));
        Assert.True(app.IsLocked);
        Assert.False(app.CanLock);
        Assert.Equal(1, test.UnlockNeeded);
        Assert.Equal(TrayState.Locked, app.TrayState);
        Assert.Equal(WindowState.Locked, app.WindowState);
        Assert.Empty(app.Inbox.Items);
        Assert.Empty(app.Inbox.Upcoming);
        Assert.Empty(app.RecentUnread);
        Assert.Empty(app.Sources.Targets);
        Assert.Empty(app.Problems.Problems);
        Assert.Null(app.Settings.Privacy);
        Assert.Null(app.Settings.Notify);
        Assert.Equal(Key, test.Credentials.Stored);
    }

    [Fact]
    public async Task AfterLockThePassphraseIsTypedAgain()
    {
        await using var test = await EncryptedAsync();
        test.Engine.Next("status", "locked");
        await test.App.LockAsync();

        test.App.Unlock.Passphrase = "correct horse";
        Assert.True(await test.App.Unlock.UnlockAsync());
        Assert.True(test.App.IsReady);
        Assert.False(test.App.IsLocked);
        Assert.NotEmpty(test.App.Inbox.Items);
        Assert.Equal(2, test.Engine.RequestsFor("unlock").Count());
    }

    [Fact]
    public async Task ACheckThatEndsAfterLockShowsNothing()
    {
        await using var test = await EncryptedAsync();
        var shown = test.Notifications.Shown.Count;
        test.Engine.Hold("check");
        var check = test.App.CheckAsync();

        test.Engine.Next("status", "locked");
        await test.App.LockAsync();
        test.Engine.Release("check");

        Assert.False(await check);
        Assert.Empty(test.App.Inbox.Items);
        Assert.Equal(shown, test.Notifications.Shown.Count);
    }

    [Fact]
    public async Task LockIsOfferedOnlyWhenEncrypted()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        Assert.False(test.App.OffersLock);
        await test.App.LockCommand.ExecuteAsync(null);
        Assert.Empty(test.Engine.RequestsFor("lock"));
        Assert.False(test.App.IsLocked);
    }

    [Fact]
    public async Task LockWhenUnusedIsOffUnlessTurnedOn()
    {
        await using var test = await EncryptedAsync();
        Assert.True(test.App.Settings.OffersAutoLock);
        Assert.Equal(0, test.App.Settings.LockIdleMinutes);
        Assert.False(test.App.Settings.LockOnScreenLock);
        test.Idle.IdleTime = TimeSpan.FromDays(30);
        test.Time.Advance(AppViewModel.IdleLookInterval);
        Assert.False(test.App.IsLocked);
    }

    [Fact]
    public async Task LocksOnceUnusedForTheChosenTime()
    {
        await using var test = await EncryptedAsync();
        test.App.Settings.LockIdleMinutes = 3 * 24 * 60;

        test.Idle.IdleTime = TimeSpan.FromDays(3) - AppViewModel.IdleLookInterval;
        test.Time.Advance(AppViewModel.IdleLookInterval);
        Assert.False(test.App.IsLocked);

        test.Engine.Next("status", "locked");
        test.Idle.IdleTime = TimeSpan.FromDays(3);
        test.Time.Advance(AppViewModel.IdleLookInterval);
        Assert.True(test.App.IsLocked);
        Assert.Single(test.Engine.RequestsFor("lock"));
    }

    [Fact]
    public async Task NeverLocksWhenUnused()
    {
        await using var test = await EncryptedAsync();
        test.App.Settings.LockIdleMinutes = 60;
        test.App.Settings.LockIdleMinutes = 0;
        Assert.Equal(0, test.LocalState.State.AutoLock?.IdleMinutes);

        test.Idle.IdleTime = TimeSpan.FromDays(30);
        await test.App.LookForIdleAsync();
        test.App.SystemSuspending();
        test.Time.Advance(TimeSpan.FromDays(30));
        test.App.SystemResumed();
        Assert.False(test.App.IsLocked);
        Assert.Empty(test.Engine.RequestsFor("lock"));
    }

    [Fact]
    public async Task TimeAsleepCountsAsUnused()
    {
        await using var test = await EncryptedAsync();
        test.App.Settings.LockIdleMinutes = 60;
        test.Idle.IdleTime = TimeSpan.FromMinutes(50);
        test.App.SystemSuspending();
        test.Time.Advance(TimeSpan.FromMinutes(20));
        Assert.False(test.App.IsLocked);

        test.Idle.IdleTime = TimeSpan.Zero;
        test.Engine.Next("status", "locked");
        test.App.SystemResumed();
        Assert.True(test.App.IsLocked);
    }

    [Fact]
    public async Task AShortSleepDoesntLock()
    {
        await using var test = await EncryptedAsync();
        test.App.Settings.LockIdleMinutes = 60;
        test.Idle.IdleTime = TimeSpan.FromMinutes(10);
        test.App.SystemSuspending();
        test.Time.Advance(TimeSpan.FromMinutes(20));
        test.App.SystemResumed();
        Assert.False(test.App.IsLocked);
    }

    [Fact]
    public async Task LockingWithWindowsIsOptIn()
    {
        await using var test = await EncryptedAsync();
        await test.App.ScreenLockedAsync();
        Assert.False(test.App.IsLocked);

        test.App.Settings.LockOnScreenLock = true;
        Assert.True(test.LocalState.State.AutoLock?.OnScreenLock);
        test.Engine.Next("status", "locked");
        await test.App.ScreenLockedAsync();
        Assert.True(test.App.IsLocked);
    }

    [Fact]
    public async Task AutoLockNeedsEncryption()
    {
        await using var test = new TestApp();
        await test.StartAsync();
        Assert.False(test.App.Settings.OffersAutoLock);

        test.App.Settings.LockOnScreenLock = true;
        test.Idle.IdleTime = TimeSpan.FromDays(30);
        await test.App.LookForIdleAsync();
        await test.App.ScreenLockedAsync();
        Assert.Empty(test.Engine.RequestsFor("lock"));
        Assert.False(test.App.IsLocked);
    }

    [Fact]
    public async Task ACheckPostsTheEnginesAlerts()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        Assert.True(await test.App.CheckAsync());

        Assert.Equal(2, test.Notifications.Shown.Count);
        var high = test.Notifications.Shown[0];
        Assert.Equal(AlertPriority.High, high.Priority);
        Assert.Equal("python/cpython", high.Target!.Display);
        Assert.Equal("git", high.Group);
        var combined = test.Notifications.Shown[1];
        Assert.Null(combined.Target);
        Assert.Equal(2, combined.Items.Count);
        Assert.Equal(NotificationRequest.MixedGroup, combined.Group);
        Assert.False(combined.IsAppUpdate);
        Assert.Equal(new DateTimeOffset(2026, 10, 29, 8, 0, 6, TimeSpan.Zero), test.App.Scheduler.LastCheck);
    }

    [Fact]
    public async Task ACheckTheCliHoldsIsRetried()
    {
        var engine = new FakeEngine().Next("check", "history_busy");
        await using var test = new TestApp(engine);
        await test.StartAsync();

        Assert.False(await test.App.CheckAsync());
        Assert.False(test.App.IsChecking);
    }

    [Fact]
    public async Task AddingPreviewsPicksASourceAddsAndChecksTheNewTarget()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var add = test.App.Sources.Add;

        engine.Next("targets.preview", "ambiguous");
        add.Value = "express";
        await add.PreviewAsync();
        Assert.Equal(AddStage.Choosing, add.Stage);
        Assert.Equal(["homebrew", "npm", "pypi"], add.Choices);

        engine.Next("targets.preview", "picked");
        await add.ChooseAsync("npm");
        Assert.Equal(AddStage.Ready, add.Stage);
        Assert.Equal("npm", engine.RequestsFor("targets.preview").Last()["source"]!.GetValue<string>());
        Assert.False(add.CanAdd);

        add.Value = "https://github.com/python/cpython";
        Assert.Equal(AddStage.Idle, add.Stage);
        await add.PreviewAsync();
        Assert.True(add.CanAdd);
        Assert.Equal("v3.14.7", add.Preview!.Newest!.Version);

        var checkedAfter = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        engine.Then("check", request =>
        {
            checkedAfter.TrySetResult();
            return FakeEngine.Answer(Fixtures.Get("check/targets"));
        });
        await add.AddAsync();
        await checkedAfter.Task.WaitAsync(TimeSpan.FromSeconds(5), Token);

        Assert.Equal(AddStage.Added, add.Stage);
        var added = engine.RequestsFor("targets.add").Single();
        Assert.Equal("git", added["source"]!.GetValue<string>());
        Assert.Equal("python/cpython", added["entries"]![0]!.GetValue<string>());
        var check = engine.RequestsFor("check").Single();
        Assert.Equal("github.com/python/cpython", check["targets"]![0]!["key"]!.GetValue<string>());
    }

    [Fact]
    public async Task AnUnrecognizedValueSaysWhy()
    {
        var engine = new FakeEngine().Next("targets.preview", "unrecognized");
        await using var test = new TestApp(engine);
        await test.StartAsync();

        await test.App.Sources.Add.StartAsync("hello there");

        Assert.Equal(AddStage.Failed, test.App.Sources.Add.Stage);
        Assert.Contains("could not be determined", test.App.Sources.Add.Error);
    }

    [Fact]
    public async Task RemovingCanForgetTheHistory()
    {
        var engine = new FakeEngine().Next("targets.remove", "wipe");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var tf2 = test.App.Sources.Targets.Single(t => t.Key == "440");

        Assert.True(await test.App.Sources.RemoveAsync(tf2, wipe: true));

        var remove = engine.RequestsFor("targets.remove").Single();
        Assert.True(remove["wipe"]!.GetValue<bool>());
        Assert.DoesNotContain(test.App.Sources.Targets, t => t.Key == "440");
    }

    [Fact]
    public async Task ImportPreviewsThenAppliesAndChecksWhatItAdded()
    {
        var engine = new FakeEngine().Next("import.preview", "path");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var import = test.App.Sources.Import;

        await import.PreviewFileAsync("/Users/me/project/package.json");
        Assert.Equal(2, import.ToAdd);
        Assert.Single(import.Preview!.Skipped);

        var checkedAfter = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        engine.Then("check", _ =>
        {
            checkedAfter.TrySetResult();
            return FakeEngine.Answer(Fixtures.Get("check/targets"));
        });
        await import.ApplyAsync();
        await checkedAfter.Task.WaitAsync(TimeSpan.FromSeconds(5), Token);

        var check = engine.RequestsFor("check").Single();
        Assert.Equal(["react-dom", "vite"], check["targets"]!.AsArray().Select(t => t!["key"]!.GetValue<string>()));
    }

    [Fact]
    public async Task SettingsGoToTheEngineAndTheScheduleFollows()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var settings = test.App.Settings;
        Assert.Empty(engine.RequestsFor("settings.set"));

        settings.DigestEnabled = true;
        await settings.PendingSave;

        var sent = engine.RequestsFor("settings.set").Single()["settings"]!.AsObject();
        Assert.Equal("18:00", sent["digest_time"]!.GetValue<string>());
        Assert.Equal(new TimeOnly(18, 0), test.App.Scheduler.DigestTime);
        Assert.Equal(new DateTimeOffset(2026, 10, 29, 18, 0, 0, TimeSpan.Zero), test.App.Scheduler.NextDigest);
    }

    [Fact]
    public async Task StartAtLoginIsOsLevel()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();

        test.App.Settings.StartAtLogin = false;

        Assert.False(test.Startup.IsEnabled);
        Assert.Empty(engine.RequestsFor("settings.set"));
    }

    [Fact]
    public async Task TheCliNoticeShowsOnce()
    {
        var engine = new FakeEngine().Next("status", "cli_ran");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.Equal(1, test.CliNotices);

        await test.App.CliNoticeShownAsync();
        Assert.True(engine.RequestsFor("settings.set").Single()["settings"]!["cli_notice_shown"]!.GetValue<bool>());
    }

    [Fact]
    public async Task AnotherClientsCheckIsNotTheCli()
    {
        var engine = new FakeEngine().Next("status", "other_client");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.Equal(0, test.CliNotices);
    }

    [Fact]
    public async Task NotificationButtonsActOnTheirItems()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();

        await test.App.HandleNotificationAsync(NotificationAction.MarkRead, ["i_8f3a1c2e9b7d4a10"]);
        var mark = engine.RequestsFor("inbox.mark").Single();
        Assert.True(mark["read"]!.GetValue<bool>());
        Assert.Contains("i_8f3a1c2e9b7d4a10", test.Notifications.Removed);

        await test.App.HandleNotificationAsync(NotificationAction.Open, ["i_2b9e5d7f0c1a3e44"]);
        Assert.Equal(["https://store.steampowered.com/news/app/440/view/5001"], test.Shell.Opened);

        await test.App.HandleNotificationAsync(NotificationAction.Open, ["i_2b9e5d7f0c1a3e44", "i_c4d1e8a2f6b39017"]);
        Assert.Equal([AppPage.Updates], test.Shown);
    }

    [Fact]
    public async Task AConfigChangeFromTheCliReloadsThePages()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        var before = engine.RequestsFor("targets.list").Count();

        await test.App.ConfigChangedAsync();

        Assert.Equal(before + 1, engine.RequestsFor("targets.list").Count());
    }

    [Fact]
    public async Task ReadyWaitsForTheFirstUnlock()
    {
        var engine = new FakeEngine().Next("status", "locked");
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.False(test.App.Ready.IsCompleted);

        test.App.Unlock.Passphrase = "correct horse";
        await test.App.Unlock.UnlockAsync();

        await test.App.Ready.WaitAsync(TimeSpan.FromSeconds(5), Token);
    }

    [Fact]
    public async Task ASnoozedItemComesBackWhenTheSnoozeEnds()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();

        engine.Then("inbox.list", _ => FakeEngine.Reply(FixtureReply("inbox.list/ok", reply =>
        {
            foreach (var item in reply["items"]!.AsArray())
            {
                if (item!["id"]!.GetValue<string>() == "i_2b9e5d7f0c1a3e44")
                {
                    item["snoozed_until"] = "2026-10-29T10:00:00Z";
                }
            }
        })));
        await test.App.HandleNotificationAsync(NotificationAction.Snooze, ["i_2b9e5d7f0c1a3e44"]);
        Assert.Equal(60, engine.RequestsFor("inbox.snooze").Single()["minutes"]!.GetValue<int>());
        Assert.Empty(test.Notifications.Shown);

        test.Time.Advance(TimeSpan.FromHours(1));

        var again = Assert.Single(test.Notifications.Shown);
        Assert.Equal("i_2b9e5d7f0c1a3e44", again.Items.Single().Id);
        Assert.Equal("steam", again.Group);
    }

    [Fact]
    public async Task LinksAddOpenAndCheck()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();

        var asked = new List<string?>();
        test.App.AddRequested += asked.Add;
        await test.App.HandleLinkAsync(YoupdatedLink.Parse("youpdated://add?url=https%3A%2F%2Fgithub.com%2Fpython%2Fcpython")!);
        Assert.Equal([AppPage.Updates], test.Shown);
        Assert.Equal(["https://github.com/python/cpython"], asked);
        Assert.Equal(AddStage.Ready, test.App.Sources.Add.Stage);
        Assert.Equal("https://github.com/python/cpython",
            engine.RequestsFor("targets.preview").Single()["value"]!.GetValue<string>());

        await test.App.HandleLinkAsync(new YoupdatedLink.Check());
        Assert.Single(engine.RequestsFor("check"));
    }

    [Fact]
    public async Task AnEngineCrashShowsUnderProblems()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();

        engine.Crash(1, "ValueError: boom");
        for (var i = 0; i < 100 && !test.App.Problems.Problems.Any(p => p.Kind == Problem.EngineKind); i++)
        {
            await Task.Delay(10, Token);
        }

        var crash = test.App.Problems.Problems[0];
        Assert.Equal(Problem.EngineKind, crash.Kind);
        Assert.Contains("ValueError: boom", crash.Message);
        Assert.Equal(TrayState.Problems, test.App.TrayState);
        Assert.Null(test.App.Scheduler.NextCheck);
    }

    [Fact]
    public async Task PausingShowsInTheTray()
    {
        await using var test = new TestApp();
        await test.StartAsync();

        test.App.PauseForHour();
        Assert.Equal(TrayState.Paused, test.App.TrayState);
        Assert.Equal(test.Time.GetUtcNow() + TimeSpan.FromHours(1), test.App.Scheduler.PausedUntil);

        test.App.Resume();
        Assert.NotEqual(TrayState.Paused, test.App.TrayState);
    }

    [Fact]
    public async Task RemovingFromThisPcClearsTheAppsTraces()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        test.Credentials.Stored = "x";
        await test.StartAsync();

        Assert.True(await test.App.RemoveFromThisPcAsync(alsoData: true));

        Assert.False(test.Startup.IsEnabled);
        Assert.True(test.UrlScheme.Unregistered);
        Assert.True(test.Notifications.Unregistered);
        Assert.Null(test.Credentials.Stored);
        Assert.True(test.DataRemover.Removed);
        Assert.Single(engine.RequestsFor("shutdown"));
    }
}
