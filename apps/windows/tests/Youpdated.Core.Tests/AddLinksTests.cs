using System.Text.Json;
using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Tests;

public class AddLinksTests
{
    private static InboxItem Post() =>
        Fixtures.Get("inbox.list/adds").Reply.ToElement().Deserialize(ContractJson.Default.InboxListReply)!.Items.Single();

    [Fact]
    public void FollowButtonsShowWhatEachLinkFollowsWhileTheSettingIsOn()
    {
        var links = AddLinks.For(Post(), true);
        Assert.Equal(["youpdated-scanning", "express"], links.Select(l => l.Name));
        Assert.Equal("PyPI", AddLinks.Detail(links[0]));
        Assert.Null(links[1].Target);
        Assert.Null(AddLinks.Detail(links[1]));
        Assert.Empty(AddLinks.For(Post(), false));
    }

    [Fact]
    public void AFollowedLinkSaysSo()
    {
        var targets = Fixtures.Get("targets.list/ok").Reply.ToElement().Deserialize(ContractJson.Default.TargetsListReply)!.Targets;
        var followed = targets[0];
        Assert.True(AddLinks.IsFollowed(new AddLink("x", followed.Source, followed.Key, "x"), targets));
        Assert.False(AddLinks.IsFollowed(new AddLink("x", "npm", "not-followed", "x"), targets));
        Assert.False(AddLinks.IsFollowed(new AddLink(followed.Key), targets));
    }

    [Fact]
    public void AnEngineBeforeThemSendsNone()
    {
        var older = Fixtures.Get("inbox.list/ok").Reply.ToElement().Deserialize(ContractJson.Default.InboxListReply)!.Items[0];
        Assert.Empty(AddLinks.For(older with { Adds = null }, true));
    }

    [Fact]
    public void OnlyTheFirstFewAreShown()
    {
        var spammed = Post() with { Adds = [.. new[] { " a ", "a", "b", "", "c", "d" }.Select(v => new AddLink(v))] };
        Assert.Equal(["a", "b", "c"], AddLinks.For(spammed, true).Select(l => l.Value));
    }

    [Fact]
    public void TheSettingDecodesAndAnEngineBeforeItCantTurnItOn()
    {
        var on = Fixtures.Get("settings.set/add_buttons").Reply.ToElement().Deserialize(ContractJson.Default.SettingsReply)!;
        Assert.True(on.Settings.AddButtons);
        var older = Fixtures.Get("settings.get/ok").Reply.DeepClone().AsObject();
        older["settings"]!.AsObject().Remove("add_buttons");
        Assert.Null(older.ToElement().Deserialize(ContractJson.Default.SettingsReply)!.Settings.AddButtons);
        Assert.Equal("{\"add_buttons\":false}", new SettingsPatch().AddButtons(false).ToJson().ToJsonString());
    }

    [Fact]
    public async Task TurningThemOnSavesTheSettingAndShowsThem()
    {
        var engine = new FakeEngine();
        await using var test = new TestApp(engine);
        await test.StartAsync();
        Assert.False(test.App.Settings.AddButtons);
        Assert.False(test.App.Feed.ShowsAddButtons);

        var settings = Fixtures.Get("settings.set/add_buttons").Reply["settings"]!.DeepClone();
        engine.Then("settings.set", _ => FakeEngine.Reply(new JsonObject { ["settings"] = settings }));
        test.App.Settings.AddButtons = true;
        await test.App.Settings.PendingSave;

        Assert.True(engine.RequestsFor("settings.set").Single()["settings"]!["add_buttons"]!.GetValue<bool>());
        Assert.True(test.App.Feed.ShowsAddButtons);
    }
}
