using Youpdated.Core.Contract;
using Youpdated.Core.Scheduling;

namespace Youpdated.Core.ViewModels;

public sealed record CombinedUpcoming(AppViewModel App, UpcomingItem Item);

public sealed record CombinedFeed(
    FeedHeading? Heading,
    (AppUpdate Update, AppViewModel App)? SelfUpdate,
    IReadOnlyList<CombinedUpcoming> Upcoming,
    IReadOnlyList<FeedSection> Sections,
    AppViewModel? Filtered)
{
    public static CombinedFeed Of(IReadOnlyList<AppViewModel> apps, bool byConfig = false)
    {
        var filtered = apps.FirstOrDefault(app => app.Feed.TargetFilter is not null);
        var shown = filtered is null ? apps : [filtered];
        var updated = shown.FirstOrDefault(app => app.Feed.SelfUpdate is not null);
        return new CombinedFeed(
            FeedHeading.Combine([.. shown.Select(app => app.Feed.Heading).OfType<FeedHeading>()]),
            updated?.Feed.SelfUpdate is { } update ? (update, updated) : null,
            [
                .. shown.SelectMany(app => app.Feed.Upcoming.Select(item => new CombinedUpcoming(app, item)))
                    .OrderBy(each => each.Item.Due ?? DateTimeOffset.MaxValue),
            ],
            shown.Count == 1 && !byConfig ? shown[0].Feed.Sections : Merge(shown, byConfig),
            filtered);
    }

    private static List<FeedSection> Merge(IReadOnlyList<AppViewModel> apps, bool byConfig)
    {
        var sections = new List<FeedSection>();
        if (byConfig)
        {
            foreach (var app in apps)
            {
                var own = app.Feed.Sections.Where(section => section.Key.Kind == FeedSectionKind.Unread).SelectMany(section => section).ToList();
                if (own.Count > 0)
                {
                    sections.Add(new FeedSection(new FeedSectionKey(FeedSectionKind.Config, app.ConfigName.Display), own) { App = app });
                }
            }
        }
        sections.AddRange(apps.SelectMany(app => app.Feed.Sections)
            .Where(section => !byConfig || section.Key.Kind != FeedSectionKind.Unread)
            .GroupBy(section => section.Key)
            .OrderBy(group => group.Key.Kind)
            .ThenBy(group => group.Key.Kind == FeedSectionKind.Priority ? (int)Enum.Parse<Priority>(group.Key.Value!) : 0)
            .ThenBy(group => group.Key.Value, StringComparer.CurrentCultureIgnoreCase)
            .Select(group => new FeedSection(group.Key, Ordered(group.SelectMany(section => section)))));
        return sections;
    }

    private static List<FeedCard> Ordered(IEnumerable<FeedCard> cards) =>
    [
        .. cards.OrderBy(card => card.IsDimmed)
            .ThenByDescending(card => card.IsDimmed ? card.When : card.Data.FoundAt)
            .ThenBy(card => card.Display, StringComparer.CurrentCultureIgnoreCase),
    ];
}

public sealed record CombinedFollowing(IReadOnlyList<FollowingRow> Starred, IReadOnlyList<FollowingGroup> Groups)
{
    public static CombinedFollowing Of(IReadOnlyList<AppViewModel> apps)
    {
        var layouts = apps.Select(app => app.Following.Layout).ToList();
        return new CombinedFollowing(
            [.. layouts.Select(layout => layout.Starred).OfType<FollowingRow>()],
            apps.Count == 1
                ? layouts[0].Groups
                :
                [
                    .. layouts.SelectMany(layout => layout.Groups)
                        .GroupBy(group => group.Label)
                        .OrderBy(group => group.Key, StringComparer.CurrentCultureIgnoreCase)
                        .Select(group => new FollowingGroup(group.Key,
                            [.. group.SelectMany(rows => rows).OrderBy(row => row.Display, StringComparer.CurrentCultureIgnoreCase)])),
                ]);
    }
}
