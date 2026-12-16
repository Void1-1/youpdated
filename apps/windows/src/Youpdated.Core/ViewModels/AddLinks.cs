using Youpdated.Core.Contract;

namespace Youpdated.Core.ViewModels;

/// <summary>An item's Add to Youpdated links</summary>
public static class AddLinks
{
    public const int Max = 3;

    /// <summary>The item's links, while enabled</summary>
    public static IReadOnlyList<AddLink> For(InboxItem item, bool enabled)
    {
        if (!enabled || item.Adds is not { } adds)
        {
            return [];
        }
        return adds
            .Select(link => link with { Value = link.Value.Trim() })
            .Where(link => link.Value.Length > 0)
            .DistinctBy(link => link.Value, StringComparer.Ordinal)
            .Take(Max)
            .ToList();
    }

    public static string? Detail(AddLink link, string browsers = "Browsers") =>
        link.Source is { } source ? SourceLabels.Label(source, link.Key, browsers) : null;

    /// <summary>If <paramref name="link"/> is already followed</summary>
    public static bool IsFollowed(AddLink link, IEnumerable<Target> targets) =>
        link.Target is { } key && targets.Any(t => t.Source == key.Source && t.Key == key.Key);
}
