using System.Globalization;
using Youpdated.Core.Contract;

namespace Youpdated.Core.ViewModels;

/// <param name="Notes">The item's notes; <c>app.release</c> has them in full</param>
public sealed record AppUpdate(Version Version, string ItemId, string ReleaseUrl, string? Notes = null, DateTimeOffset? Published = null)
{
    public const string Repository = "Void1-1/youpdated";

    /// <summary>The self-watch target's key</summary>
    public const string SelfKey = "github.com/" + Repository;

    public string DisplayVersion => Version.Build > 0
        ? Version.ToString(3)
        : Version.ToString(2);

    public string FileName => $"Youpdated-{Version.ToString(3)}-Windows-x64.zip";

    public string Tag => TagFor(Version);

    public static string TagFor(Version version) => TagPrefix + version.ToString(3);

    /// <summary>A release's page</summary>
    public static string ReleasePage(Version version) => $"https://github.com/{Repository}/releases/tag/{TagFor(version)}";

    public Uri DownloadUrl => new(
        $"https://github.com/{Repository}/releases/download/{TagPrefix}{Version.ToString(3)}/{FileName}");

    public static AppUpdate? From(InboxItem item, InstalledVersion current)
    {
        if (!item.Starred || ParseTag(item.Version ?? item.Title) is not { } version || !current.IsOlderThan(version))
        {
            return null;
        }
        return new AppUpdate(version, item.Id, item.Url, item.Body, item.Published);
    }

    /// <summary>The item for the release the app runs now, read or not</summary>
    public static InboxItem? ItemFor(InstalledVersion current, IEnumerable<InboxItem> items) =>
        items.FirstOrDefault(item => item.Starred && ParseTag(item.Version ?? item.Title) is { } version && version == current.Number);

    /// <summary>The newest update in <paramref name="items"/>, if any is newer than <paramref name="current"/></summary>
    public static AppUpdate? Newest(IEnumerable<InboxItem> items, InstalledVersion current) =>
        items.Select(item => From(item, current)).OfType<AppUpdate>().MaxBy(update => update.Version);


    public const string TagPrefix = "app-windows-v";


    public static Version? ParseTag(string tag)
    {
        var text = tag.Trim();
        if (!text.StartsWith(TagPrefix, StringComparison.OrdinalIgnoreCase))
        {
            return null;
        }
        text = text[TagPrefix.Length..];
        var parts = text.Split('.');
        if (parts.Length is < 2 or > 3 || !parts.All(part => part.Length > 0 && part.All(char.IsAsciiDigit)))
        {
            return null;
        }
        var numbers = parts.Select(part => int.Parse(part, CultureInfo.InvariantCulture)).ToArray();
        return new Version(numbers[0], numbers[1], numbers.Length == 3 ? numbers[2] : 0);
    }

}

/// <summary>Fetches an update's .zip into a folder</summary>
public sealed class UpdateDownloader(HttpClient http)
{
    public Task<string> DownloadAsync(
        AppUpdate update, string folder, IProgress<double>? progress = null, CancellationToken cancellationToken = default) =>
        DownloadAsync(update.DownloadUrl, Path.Combine(folder, update.FileName), progress, cancellationToken);

    /// <summary><paramref name="url"/> to <paramref name="path"/>, through <see cref="AppInstall.Client"/>'s proxy when <paramref name="proxy"/> has one</summary>
    public async Task<string> DownloadAsync(
        Uri url, string path, IProgress<double>? progress = null, CancellationToken cancellationToken = default, string? proxy = null)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        var partial = path + ".download";
        var client = AppInstall.Client(proxy, http);
        try
        {
            await FetchAsync(client, url, partial, progress, cancellationToken).ConfigureAwait(false);
        }
        finally
        {
            if (client != http)
            {
                client.Dispose();
            }
        }
        File.Move(partial, path, overwrite: true);
        progress?.Report(1);
        return path;
    }

    private static async Task FetchAsync(HttpClient http, Uri url, string partial, IProgress<double>? progress, CancellationToken cancellationToken)
    {
        using (var response = await http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, cancellationToken).ConfigureAwait(false))
        {
            response.EnsureSuccessStatusCode();
            var total = response.Content.Headers.ContentLength;
            await using var source = await response.Content.ReadAsStreamAsync(cancellationToken).ConfigureAwait(false);
            await using var target = File.Create(partial);
            var buffer = new byte[81920];
            long copied = 0;
            int read;
            while ((read = await source.ReadAsync(buffer, cancellationToken).ConfigureAwait(false)) > 0)
            {
                await target.WriteAsync(buffer.AsMemory(0, read), cancellationToken).ConfigureAwait(false);
                copied += read;
                if (total is > 0)
                {
                    progress?.Report((double)copied / total.Value);
                }
            }
        }
    }
}
