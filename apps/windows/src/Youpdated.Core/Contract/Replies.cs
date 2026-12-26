namespace Youpdated.Core.Contract;

// The fields of each op's ok reply; `id` and `ok` read by EngineConnection

public sealed record HelloReply(string Engine, int Contract, IReadOnlyList<string> Ops, string? Commit, bool Encryption);

public sealed record UnlockReply(Encrypted Encrypted);

/// <param name="Key">base64; null when nothing is encrypted</param>
public sealed record KeyReply(string? Key, string? KeyId = null);

/// <summary><c>encryption.enable</c>, <c>.change</c>, and <c>.disable</c></summary>
public sealed record EncryptionReply(Encrypted Encrypted);

/// <param name="Default">Also set when there's no config with that name, see <paramref name="DefaultError"/></param>
public sealed record ConfigsReply(IReadOnlyList<ConfigInfo> Configs, string? Default, string? DefaultError);

public sealed record DefaultConfigReply(string Default);

public sealed record RenameConfigReply(string Name);

public sealed record RemoveConfigReply(string Removed);

public sealed record MergeReply(IReadOnlyList<MergedConfig> Merged);

/// <param name="Locked">false when nothing is encrypted</param>
public sealed record LockReply(bool Locked);

public sealed record StatusReply(
    bool Locked,
    Encrypted Encrypted,
    string? ConfigPath,
    bool ConfigExists,
    string? ConfigError,
    string HistoryPath,
    DateTimeOffset? LastRun,
    string? LastRunBy,
    string? SelfWatch,
    Counts? Counts,
    // `user_agent: youpdated` on an encrypted, proxied setup
    string? NamedUserAgent = null,
    // `hello`'s client name for the client whose check ran last, when LastRunBy is `app`
    string? LastRunClient = null);

public sealed record CheckReply(
    DateTimeOffset CheckedAt,
    int New,
    IReadOnlyList<InboxItem> Items,
    IReadOnlyList<TargetRef> Baselined,
    IReadOnlyList<Problem> Errors,
    IReadOnlyList<string> Warnings,
    IReadOnlyList<Problem> NotifyFailures,
    IReadOnlyList<Alert> Alerts,
    int Held,
    int Unread,
    // Nothing could be connected to, and nothing was recorded
    bool Unreachable = false);

public sealed record InboxListReply(IReadOnlyList<InboxItem> Items, string? Cursor, int Total, int Unread);

public sealed record InboxMarkReply(int Changed, int Unread);

public sealed record InboxSnoozeReply(DateTimeOffset Until);

public sealed record InboxDeleteReply(int Deleted, int Unread);

public sealed record UpcomingListReply(IReadOnlyList<UpcomingItem> Items);

public sealed record TargetsListReply(IReadOnlyList<Target> Targets);

public sealed record PreviewReply(
    string Source,
    string Entry,
    string Key,
    string Display,
    bool AlreadyWatching,
    PreviewItem? Newest,
    string? FetchError,
    // Its items can have versions
    bool Versioned = true,
    // The fetch failed for want of a connection. An engine before it sends none
    bool Unreachable = false);

/// <summary>What <c>pending.list</c>, <c>pending.add</c>, and <c>pending.remove</c> leave in the queue</summary>
public sealed record PendingReply(IReadOnlyList<PendingItem> Items);

public sealed record PendingResolveReply(IReadOnlyList<TargetRef> Targets, bool Unreachable, IReadOnlyList<PendingItem> Items);

public sealed record TargetsAddReply(
    string Section,
    IReadOnlyList<string> Added,
    IReadOnlyList<string> Skipped,
    IReadOnlyList<TargetRef> Targets);

public sealed record TargetsRemoveReply(IReadOnlyList<string> Removed, Wiped? Wiped);

public sealed record ImportPreviewReply(
    IReadOnlyList<SourceEntries> Add,
    IReadOnlyList<SourceEntries> Already,
    IReadOnlyList<Skipped> Skipped,
    IReadOnlyList<string> Warnings);

public sealed record ImportApplyReply(
    IReadOnlyList<SourceEntries> Added,
    IReadOnlyList<Skipped> Skipped,
    IReadOnlyList<string> Warnings,
    IReadOnlyList<TargetRef> Targets);

public sealed record SettingsReply(Settings Settings);

public sealed record PrivacyReply(Privacy Privacy);

public sealed record NotifyReply(Notify Notify);

public sealed record PriorityReply(Priority Priority);

public sealed record InstalledReply(string? Installed, bool UpdateAvailable);

/// <summary>A followed item's rules: <c>filters.get</c> and <c>filters.set</c></summary>
/// <param name="Match">Globs; empty keeps every version</param>
/// <param name="SkipPrereleasesInherited">The config skips them for the source</param>
/// <param name="Reason">Why it isn't editable</param>
public sealed record Filters(
    IReadOnlyList<string> Match,
    bool SkipPrereleases,
    bool SkipPrereleasesInherited,
    Bump Bump,
    string? Min,
    bool Editable,
    string? Reason,
    // Tags of its items the source offers to skip, each a toggle. An engine before them sends none
    IReadOnlyList<FilterSkipTag>? SkipTags = null);

/// <summary>A tag the Filters dialog offers to skip: <c>short</c>, <c>upcoming</c></summary>
/// <param name="Inherited">The config skips it for the whole source</param>
public sealed record FilterSkipTag(string Tag, bool Skipped, bool Inherited);

public sealed record FilterVersion(string Version, bool Prerelease, bool Kept);

/// <summary>A glob to offer</summary>
public sealed record FilterPattern(string Pattern, string Label, int Count);

public sealed record FiltersPreview(
    IReadOnlyList<FilterVersion> Versions,
    int Kept,
    IReadOnlyList<FilterPattern> Patterns,
    string? FetchError);

public sealed record ProblemsListReply(IReadOnlyList<Problem> Problems, DateTimeOffset? CheckedAt);

public sealed record DigestReply(
    IReadOnlyList<InboxItem> Items,
    IReadOnlyList<Alert> Alerts,
    IReadOnlyList<Problem> NotifyFailures,
    bool Unreachable = false);

public sealed record SnapshotReply(string Path, bool Redacted, int Items);

public sealed record ConfigInitReply(string ConfigPath, bool Created, bool SelfWatchAdded);

public sealed record EmptyReply;

/// <summary><c>icon.get</c></summary>
public sealed record IconReply(Icon? Icon);

/// <summary><c>app.release</c>: one of the apps' releases, with its notes</summary>
public sealed record AppReleaseReply(AppRelease Release);

public sealed record AppRelease(
    string Tag,
    string Name,
    string? Notes,
    string? Url,
    DateTimeOffset? Published,
    bool Prerelease,
    IReadOnlyList<AppReleaseAsset> Assets);

public sealed record AppReleaseAsset(string Name, string Url, long? Size, string? Sha256);

public sealed record ProgressEvent(string Event, int Done, int Of, TargetRef? Target = null, bool? Failed = null)
{
    public const string Name = "progress";
}

public sealed record IconEvent(string Event, TargetKey Target)
{
    public const string Name = "icon";
}
