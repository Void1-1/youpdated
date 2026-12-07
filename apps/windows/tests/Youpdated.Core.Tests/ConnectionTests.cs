using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.Scheduling;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

/// <summary>Checks and additions without a connection</summary>
public class ConnectionTests
{
    private static readonly DateTimeOffset LastRun = new(2026, 10, 29, 8, 0, 6, TimeSpan.Zero);

    private static async Task<TestApp> StartAsync(FakeEngine engine)
    {
        var test = new TestApp(engine);
        await test.StartAsync();
        return test;
    }

    private static async Task WaitFor(Func<bool> condition)
    {
        for (var i = 0; i < 400 && !condition(); i++)
        {
            await Task.Delay(5, TestContext.Current.CancellationToken);
        }
        Assert.True(condition());
    }

    private static int Count(TestApp test, string op) => test.Engine.RequestsFor(op).Count();

    private static JsonObject Item(string id, string? error = null) => new()
    {
        ["id"] = id, ["value"] = id, ["source"] = "npm", ["display"] = id, ["priority"] = "normal",
        ["installed"] = null, ["added_at"] = "2026-10-29T13:05:00Z", ["error"] = error,
    };

    private static JsonObject Items(params JsonObject[] items) => new() { ["items"] = new JsonArray([.. items]) };

    private static JsonObject Resolved(bool unreachable, params JsonObject[] items) => new()
    {
        ["targets"] = new JsonArray(), ["unreachable"] = unreachable, ["items"] = new JsonArray([.. items]),
    };

    [Fact]
    public async Task ADueCheckWaitsForANetwork()
    {
        await using var test = await StartAsync(new FakeEngine());
        test.App.NetworkChanged(available: false);
        Assert.Equal(Connection.Offline, test.App.Connection);
        Assert.Equal(TrayState.Offline, test.App.TrayState);
        Assert.StartsWith("Since this morning · Offline · Checked", test.App.Feed.HeadingLineText);

        test.Time.Advance(TimeSpan.FromHours(6));
        Assert.Equal(0, Count(test, "check"));
        Assert.Null(test.App.Scheduler.NextCheck);

        test.App.NetworkChanged(available: true);
        Assert.Equal(Connection.Online, test.App.Connection);
        test.Time.Advance(Backoff.Settle - TimeSpan.FromSeconds(1));
        Assert.Equal(0, Count(test, "check"));
        test.Time.Advance(TimeSpan.FromSeconds(1));
        await WaitFor(() => Count(test, "check") == 1);
    }

    [Fact]
    public async Task ANetworkComingBackChecksOnlyWhenDue()
    {
        await using var test = await StartAsync(new FakeEngine());
        test.App.NetworkChanged(available: false);
        test.App.NetworkChanged(available: true);
        test.Time.Advance(TimeSpan.FromMinutes(1));
        Assert.Equal(0, Count(test, "check"));
    }

    [Fact]
    public async Task ReachingNothingIsntACheck()
    {
        var engine = new FakeEngine();
        for (var i = 0; i < 3; i++)
        {
            engine.Next("check", "unreachable");
        }
        await using var test = await StartAsync(engine);
        var app = test.App;
        var problems = app.Problems.Problems;

        await app.CheckAsync();
        Assert.Equal(Connection.Unreachable, app.Connection);
        Assert.Equal(TrayState.Offline, app.TrayState);
        Assert.Contains("No connection · Checked", app.Feed.HeadingLineText);
        Assert.Equal(LastRun, app.Scheduler.LastCheck);
        Assert.Equal(problems, app.Problems.Problems);
        Assert.Empty(test.Notifications.Shown);

        // Tried again after 2 minutes, then 5, then 15
        foreach (var (minutes, count) in new[] { (2, 2), (5, 3), (15, 4) })
        {
            Assert.Equal(test.Time.GetUtcNow() + TimeSpan.FromMinutes(minutes), app.Scheduler.NextCheck);
            test.Time.Advance(TimeSpan.FromMinutes(minutes));
            await WaitFor(() => Count(test, "check") == count && !app.IsChecking);
            await SettledAsync();
        }
        await WaitFor(() => app.Connection == Connection.Online);
        Assert.NotEqual(TrayState.Offline, app.TrayState);
    }

    [Fact]
    public async Task AnotherNetworkIsTriedSooner()
    {
        await using var test = await StartAsync(new FakeEngine().Next("check", "unreachable"));
        await test.App.CheckAsync();
        test.App.NetworkChanged(available: true);
        test.Time.Advance(Backoff.Settle);
        await WaitFor(() => Count(test, "check") == 2 && test.App.Connection == Connection.Online);
    }

    [Fact]
    public async Task CheckNowStillTriesWhileOffline()
    {
        await using var test = await StartAsync(new FakeEngine());
        test.App.NetworkChanged(available: false);
        await test.App.CheckAsync();
        Assert.Equal(1, Count(test, "check"));
    }

    [Fact]
    public async Task OneTargetsServerBeingDownIsItsOwnProblem()
    {
        await using var test = await StartAsync(new FakeEngine().Next("check", "unreachable"));
        var react = new TargetKey("npm", "react");
        await test.App.CheckAsync([react]);
        Assert.Equal(Connection.Online, test.App.Connection);
        Assert.Contains(test.App.Problems.Problems, problem => problem.Key == "react");

        await test.App.RefreshAsync();
        Assert.Contains(test.App.Problems.Problems, problem => problem.Key == "react");
        await test.App.CheckAsync([react]);
        Assert.DoesNotContain(test.App.Problems.Problems, problem => problem.Key == "react");
    }

    [Fact]
    public async Task AProxyThatIsDownIsAProblem()
    {
        static IEnumerable<JsonObject> Down(JsonObject _) => FakeEngine.Error("proxy_unreachable", "cannot reach the proxy");
        await using var test = await StartAsync(new FakeEngine().Then("check", Down).Then("check", Down));
        test.Time.Advance(test.App.Scheduler.NextCheck!.Value - test.Time.GetUtcNow());
        await WaitFor(() => Count(test, "check") == 1 && !test.App.IsChecking);
        await SettledAsync();
        Assert.Equal(Connection.Online, test.App.Connection);
        Assert.Equal(TrayState.Problems, test.App.TrayState);
        Assert.Equal(test.Time.GetUtcNow() + TimeSpan.FromMinutes(2), test.App.Scheduler.NextCheck);

        // listed once, however often it fails
        await test.App.CheckAsync();
        var problem = Assert.Single(test.App.Problems.Problems, problem => problem.Kind == Problem.ProxyKind);
        Assert.Equal("cannot reach the proxy", problem.Message);
        Assert.Equal(test.Time.GetUtcNow() + TimeSpan.FromMinutes(5), test.App.Scheduler.NextCheck);

        // checked now, or the fixture's time would be due again at once
        test.Engine.Then("check", _ =>
        {
            var reply = Fixtures.Get("check/ok").Reply.DeepClone().AsObject();
            reply["checked_at"] = TimestampConverter.ToWire(test.Time.GetUtcNow());
            return [reply];
        });
        Assert.True(AppViewModel.CanRetry(problem));
        Assert.True(await test.App.RetryAsync(problem));
        Assert.DoesNotContain(test.App.Problems.Problems, problem => problem.Kind == Problem.ProxyKind);
    }

    [Fact]
    public async Task WithoutANetworkTheProxyIsntTheProblem()
    {
        var engine = new FakeEngine().Then("check", _ => FakeEngine.Error("proxy_unreachable", "cannot reach the proxy"));
        await using var test = await StartAsync(engine);
        test.App.NetworkChanged(available: false);
        await test.App.CheckAsync();
        Assert.DoesNotContain(test.App.Problems.Problems, problem => problem.Kind == Problem.ProxyKind);
        Assert.Equal(TrayState.Offline, test.App.TrayState);

        test.App.NetworkChanged(available: true);
        test.Time.Advance(Backoff.Settle);
        await WaitFor(() => Count(test, "check") == 2);
    }

    [Fact]
    public async Task FollowingOfflineWaitsThenAdds()
    {
        var engine = new FakeEngine().Next("targets.preview", "unreachable").Then("pending.resolve", _ =>
        {
            var reply = (JsonObject)Fixtures.Get("pending.resolve/ok").Reply.DeepClone();
            reply["items"] = new JsonArray();
            return [reply];
        });
        await using var test = await StartAsync(engine);
        test.App.NetworkChanged(available: false);
        var add = test.App.Sources.Add;
        await add.StartAsync("wget");
        Assert.True(add.WaitsForConnection);
        Assert.True(add.CanAdd);
        add.Priority = Priority.High;
        add.Installed = " 1.25.0 ";
        await add.AddAsync();

        Assert.Equal(AddStage.Added, add.Stage);
        var request = Assert.Single(engine.RequestsFor("pending.add"));
        Assert.Equal("formula/wget", request["value"]!.GetValue<string>());
        Assert.Equal("homebrew", request["source"]!.GetValue<string>());
        Assert.Equal("high", request["priority"]!.GetValue<string>());
        Assert.Equal("1.25.0", request["installed"]!.GetValue<string>());
        Assert.Equal(0, Count(test, "targets.add"));
        Assert.Equal(["wget"], test.App.Following.Pending.Select(item => item.Display));
        Assert.EndsWith("1 pending", test.App.Feed.HeadingLineText);

        test.Time.Advance(TimeSpan.FromMinutes(10));
        Assert.Equal(0, Count(test, "pending.resolve"));

        test.App.NetworkChanged(available: true);
        test.Time.Advance(Backoff.Settle);
        await WaitFor(() => Count(test, "check") == 1);
        Assert.Equal(1, Count(test, "pending.resolve"));
        Assert.Empty(test.App.Following.Pending);
        var target = Assert.Single(engine.RequestsFor("check").Single()["targets"]!.AsArray())!;
        Assert.Equal("formula/wget", target["key"]!.GetValue<string>());
    }

    [Fact]
    public async Task WithANetworkItWaitsBeforeTryingAgain()
    {
        await using var test = await StartAsync(new FakeEngine().Next("targets.preview", "unreachable"));
        await test.App.Sources.Add.StartAsync("wget");
        await test.App.Sources.Add.AddAsync();
        test.Time.Advance(TimeSpan.FromSeconds(119));
        Assert.Equal(0, Count(test, "pending.resolve"));
        test.Time.Advance(TimeSpan.FromSeconds(1));
        await WaitFor(() => Count(test, "pending.resolve") == 1);
    }

    [Fact]
    public async Task WhatOnlyALookupCanPlaceWaitsAsTyped()
    {
        var engine = new FakeEngine().Next("targets.preview", "unreachable_lookup");
        await using var test = await StartAsync(engine);
        const string Video = "https://www.youtube.com/watch?v=dQw4w9WgXcQ";
        await test.App.Sources.Add.StartAsync(Video);
        Assert.Equal(AddStage.Unplaced, test.App.Sources.Add.Stage);
        Assert.True(test.App.Sources.Add.WaitsForConnection);
        await test.App.Sources.Add.AddAsync();
        var request = Assert.Single(engine.RequestsFor("pending.add"));
        Assert.Equal(Video, request["value"]!.GetValue<string>());
        Assert.Null(request["source"]);
    }

    [Fact]
    public async Task AnOlderEngineFollowsRightAway()
    {
        var engine = new FakeEngine().Next("targets.preview", "unreachable").Then("hello", _ =>
        {
            var hello = (JsonObject)Fixtures.Get("hello/ok").Reply.DeepClone();
            hello["ops"] = new JsonArray([.. hello["ops"]!.AsArray()
                .Select(op => op!.GetValue<string>())
                .Where(op => !op.StartsWith("pending.", StringComparison.Ordinal))
                .Select(op => (JsonNode?)op)]);
            return [hello];
        });
        await using var test = await StartAsync(engine);
        Assert.Equal(0, Count(test, "pending.list"));
        await test.App.Sources.Add.StartAsync("wget");
        Assert.False(test.App.Sources.Add.WaitsForConnection);
        await test.App.Sources.Add.AddAsync();
        Assert.Equal(1, Count(test, "targets.add"));
    }

    [Fact]
    public async Task PendingAdditionsStopWhenNothingConnects()
    {
        JsonObject[] Four() => [Item("p1"), Item("p2"), Item("p3"), Item("p4")];
        var engine = new FakeEngine().Then("pending.list", _ => FakeEngine.Reply(Items(Four())));
        for (var i = 0; i < 4; i++)
        {
            engine.Then("pending.resolve", _ => FakeEngine.Reply(Resolved(unreachable: true, Four())));
        }
        await using var test = await StartAsync(engine);
        List<string> Asked() => [.. engine.RequestsFor("pending.resolve").Select(request => request["item"]!.GetValue<string>())];

        test.Time.Advance(TimeSpan.Zero);
        await WaitFor(() => Asked().Count == 2 && test.App.Following.Resolving is null);
        await Task.Delay(50, TestContext.Current.CancellationToken);
        test.Time.Advance(TimeSpan.FromSeconds(119));
        Assert.Equal(["p1", "p2"], Asked());
        test.Time.Advance(TimeSpan.FromSeconds(1));
        await WaitFor(() => Asked().Count == 4);
        Assert.Equal(["p1", "p2", "p3", "p4"], Asked());
    }

    [Fact]
    public async Task OneThatCantBeAddedWaitsForYou()
    {
        var engine = new FakeEngine()
            .Then("pending.list", _ => FakeEngine.Reply(Items(Item("nope", "no package named `nope`"))))
            .Then("pending.resolve", _ => FakeEngine.Reply(Resolved(unreachable: false, Item("nope", "no package named `nope`"))));
        await using var test = await StartAsync(engine);
        test.Time.Advance(TimeSpan.FromHours(1));
        Assert.Equal(0, Count(test, "pending.resolve"));
        await test.App.RetryPendingAsync(test.App.Following.Pending[0]);
        Assert.Equal(1, Count(test, "pending.resolve"));
        Assert.Single(test.App.Following.Pending);
    }

    /// <summary>A digest set for 18:00 that's due without a network</summary>
    private static async Task<TestApp> DigestDueAsync(FakeEngine engine)
    {
        engine.Next("digest.send", "unreachable");
        var test = await StartAsync(engine);
        test.App.Scheduler.Configure(TimeSpan.FromHours(6), new TimeOnly(18, 0));
        test.App.NetworkChanged(available: false);
        test.Time.Advance(TimeSpan.FromHours(9));
        await WaitFor(() => Digests(test).Count == 1);
        await SettledAsync();
        return test;
    }

    private static Task SettledAsync() => Task.Delay(50, TestContext.Current.CancellationToken);

    private static List<bool> Digests(TestApp test) =>
        [.. test.Engine.RequestsFor("digest.send").Select(request => request["wait"]?.GetValue<bool>() ?? false)];

    [Fact]
    public async Task ADigestWaitsForItsWebhooks()
    {
        var engine = new FakeEngine().Next("check", "unreachable").Next("check", "unreachable");
        await using var test = await DigestDueAsync(engine);
        Assert.Equal([true], Digests(test));
        Assert.Empty(test.Notifications.Shown);
        test.Time.Advance(TimeSpan.FromHours(1));
        await SettledAsync();
        Assert.Single(Digests(test));

        engine.Next("digest.send", "unreachable");
        test.App.NetworkChanged(available: true);
        test.Time.Advance(Backoff.Settle);
        await WaitFor(() => Digests(test).Count == 2 && test.App.Connection == Connection.Unreachable);
        await SettledAsync();

        test.Time.Advance(TimeSpan.FromMinutes(2));
        await WaitFor(() => Digests(test).Count == 3 && test.Notifications.Shown.Count > 0);
        await SettledAsync();
        Assert.Equal([true, true, true], Digests(test));
        Assert.Equal(new DateTimeOffset(2026, 10, 30, 18, 0, 0, TimeSpan.Zero), test.App.Scheduler.NextDigest);
    }

    [Fact]
    public async Task AWebhookThatsGoneDoesntHoldTheDigestForever()
    {
        await using var test = await DigestDueAsync(new FakeEngine());
        // Reaches something
        await test.App.CheckAsync();
        test.App.NetworkChanged(available: true);
        test.Time.Advance(Backoff.Settle);
        await WaitFor(() => Digests(test).Count == 2);
        await SettledAsync();
        Assert.Equal([true, false], Digests(test));
        Assert.False(test.App.Scheduler.DigestLastTry);
    }

    [Fact]
    public async Task LookupsWithoutAConnectionAreTriedOnce()
    {
        var engine = new FakeEngine().Next("targets.preview", "ok").Next("targets.preview", "unreachable");
        await using var test = await StartAsync(engine);
        var add = test.App.Sources.Add;
        await add.StartAsync("react");
        await add.StartAsync("wget");
        await add.StartAsync("react");
        await add.StartAsync("react");
        test.App.NetworkChanged(available: false);
        await add.StartAsync("react");
        Assert.Equal([true, true, false, true, false],
            engine.RequestsFor("targets.preview").Select(request => request["retry"]?.GetValue<bool>() ?? true));
    }

    [Fact]
    public async Task PendingAdditionsCanBeCanceled()
    {
        var engine = new FakeEngine().Next("pending.list", "two").Next("pending.remove", "ok").Next("pending.remove", "all");
        await using var test = new TestApp(engine);
        test.App.NetworkChanged(available: false);
        await test.StartAsync();
        var following = test.App.Following;
        Assert.Equal(2, following.Pending.Count);

        await following.CancelPendingAsync(following.Pending[0]);
        Assert.Single(following.Pending);
        Assert.Equal("5f1c0a9be27d4e83", engine.RequestsFor("pending.remove").Single()["ids"]![0]!.GetValue<string>());

        await following.CancelPendingAsync(null);
        Assert.Empty(following.Pending);
        Assert.Null(engine.RequestsFor("pending.remove").Last()["ids"]);
        Assert.DoesNotContain("pending", test.App.Feed.HeadingLineText);
    }
}
