using System.Text.Json.Serialization;

namespace Youpdated.Core.Contract;

// Contract v1 types (apps/contract/v1/contract.schema.json)

[JsonConverter(typeof(JsonStringEnumConverter<Priority>))]
public enum Priority
{
    [JsonStringEnumMemberName("high")] High,
    [JsonStringEnumMemberName("normal")] Normal,
    [JsonStringEnumMemberName("low")] Low,
}

/// <summary><c>versions: {bump:}</c>: <c>any</c> reports every version, else the related number</summary>
[JsonConverter(typeof(JsonStringEnumConverter<Bump>))]
public enum Bump
{
    [JsonStringEnumMemberName("any")] Any,
    [JsonStringEnumMemberName("patch")] Patch,
    [JsonStringEnumMemberName("minor")] Minor,
    [JsonStringEnumMemberName("major")] Major,
}

public sealed record TargetKey(string Source, string Key);

public sealed record TargetRef(string Source, string Key, string Display)
{
    public TargetKey AsKey() => new(Source, Key);
}

public sealed record Target(
    string Source,
    string Key,
    string Display,
    Priority Priority,
    bool Starred,
    DateTimeOffset? LastChecked,
    string? LastError,
    int Unread,
    // Null until target's first item
    TargetLatest? Latest,
    // The entry's `installed:` version as written. An engine before installed versions sends neither
    string? Installed = null,
    // A release later than Installed has been seen
    bool UpdateAvailable = false,
    // Its items can have versions. False for videos and news posts: no version filters or installed version.
    // An engine before it sends neither
    bool Versioned = true,
    // What one of its items is called, in English: "video", "post", "update"
    string Noun = "update")
{
    public TargetKey AsKey() => new(Source, Key);
}

public sealed record InboxItem(
    string Id,
    string Source,
    string Target,
    string Display,
    string Title,
    string Url,
    string? Version,
    DateTimeOffset? Published,
    IReadOnlyList<string> Tags,
    string? Body,
    DateTimeOffset FoundAt,
    bool Read,
    bool Baseline,
    Priority Priority,
    bool Starred,
    DateTimeOffset? SnoozedUntil,
    // Its body's Add to Youpdated links, when add_buttons is on. Missing from older engines
    IReadOnlyList<AddLink>? Adds = null)
{
    public TargetKey TargetKey => new(Source, Target);

    /// <summary>When it came out, or when it was found if no date</summary>
    public DateTimeOffset When => Published ?? FoundAt;
}

/// <summary>An Add to Youpdated link in an item's body, and what it would follow</summary>
public sealed record AddLink(string Value, string? Source = null, string? Key = null, string? Display = null)
{
    public TargetKey? Target => Source is { } source && Key is { } key ? new TargetKey(source, key) : null;

    public string Name => string.IsNullOrWhiteSpace(Display) ? Value : Display;
}

/// <summary>An unreleased item. A check reports it as new once it's out</summary>
public sealed record UpcomingItem(
    string Id,
    string Source,
    string Target,
    string Display,
    string Title,
    string Url,
    string? Version,
    DateTimeOffset? Published,
    DateTimeOffset? Due,
    IReadOnlyList<string> Tags,
    string? Body,
    DateTimeOffset FoundAt,
    Priority Priority,
    bool Starred)
{
    public TargetKey TargetKey => new(Source, Target);
}

/// <summary>The newest item the engine has seen for a target</summary>
public sealed record TargetLatest(string? Version, string Title, DateTimeOffset? Published);

public sealed record PreviewItem(string Title, string Url, string? Version, DateTimeOffset? Published);

public sealed record Problem(
    string Kind,
    string Source,
    string Target,
    string Message,
    // The failing target's key
    string? Key)
{
    public const string SourceKind = "source";
    public const string NotifyKind = "notify";
    public const string ConfigKind = "config";

    /// <summary>App-side: the engine crashed or couldn't start</summary>
    public const string EngineKind = "engine";

    /// <summary>App-side: a check couldn't connect to the proxy, so nothing was sent</summary>
    public const string ProxyKind = "proxy";
}

[JsonConverter(typeof(JsonStringEnumConverter<AlertPriority>))]
public enum AlertPriority
{
    [JsonStringEnumMemberName("high")] High,
    [JsonStringEnumMemberName("normal")] Normal,
}

public sealed record Alert(AlertPriority Priority, TargetRef? Target, IReadOnlyList<string> ItemIds);

public sealed record Settings(
    int CheckIntervalHours,
    string? DigestTime,
    bool OsNotifications,
    bool SelfWatchDeclined,
    bool CliNoticeShown,
    bool ShowIcons,
    bool? AddButtons = null,
    // Contributors' GitHub pictures with ShowIcons
    bool ContributorIcons = false)
{
    public static IReadOnlyList<int> IntervalChoices { get; } = [1, 3, 6, 12, 24];

    public static Settings Defaults { get; } = new(6, null, true, false, false, false);

    /// <summary>The digest time as local time</summary>
    public TimeOnly? Digest =>
        DigestTime is { } text && TimeOnly.TryParseExact(text, "HH:mm", out var time) ? time : null;
}

/// <summary>The config's <c>settings.privacy</c></summary>
public sealed record Privacy(
    string? Proxy,
    bool FastMode,
    string UserAgent,
    IReadOnlyList<double> Jitter,
    int Concurrency,
    double Timeout);

/// <summary>A list in the contract</summary>
public sealed record Header(string Name, string Value);

/// <summary>A <c>settings.notify.webhooks</c> entry</summary>
/// <param name="Format">One of <see cref="WebhookFormats.All"/>, a string for formats newer than this app;
/// null is Automatic, guessed from the URL</param>
/// <param name="Priority">The lowest target priority it gets</param>
/// <param name="Digest">Holds normal items while a digest time is set</param>
public sealed record Webhook(string Url, string? Format, IReadOnlyList<Header> Headers, Priority Priority, bool Digest)
{
    public static Webhook New() => new("", null, [], Priority.Normal, true);

    /// <summary>The format the engine sends as, from replies only</summary>
    public string? SendsAs { get; init; }

    /// <summary>Each update says the target's installed version</summary>
    [JsonIgnore]
    public bool ShowInstalled { get => ShowInstalledSent ?? true; init => ShowInstalledSent = value; }

    [JsonPropertyName("show_installed")]
    public bool? ShowInstalledSent { get; init; }

    public static bool IsValidUrl(string url) =>
        Uri.TryCreate(url.Trim(), UriKind.Absolute, out var uri)
        && (uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps)
        && uri.Host.Length > 0;
}

public static class WebhookFormats
{
    public static IReadOnlyList<string> All { get; } = ["json", "discord", "slack", "ntfy"];
}

/// <summary><c>settings.notify.command</c>, run once per update</summary>
/// <param name="Run">As written, <c>{title}</c>-style placeholders included</param>
public sealed record NotifyCommand(string Run, Priority Priority, bool Digest);

/// <summary>The config's <c>settings.notify</c></summary>
/// <param name="Timeout">Seconds a command may run</param>
public sealed record Notify(IReadOnlyList<Webhook> Webhooks, NotifyCommand? Command, double Timeout);

public sealed record Encrypted(bool Config, bool History)
{
    public bool Any => Config || History;
}

/// <summary>An addition made without a connection</summary>
/// <param name="Source">Null when only looking it up can tell</param>
/// <param name="Error">Why it wasn't added when it was looked up</param>
public sealed record PendingItem(
    string Id,
    string Value,
    string? Source,
    string Display,
    Priority Priority,
    string? Installed,
    DateTimeOffset AddedAt,
    string? Error);

/// <summary>A named config, from <c>configs.list</c></summary>
public sealed record ConfigInfo(
    string Name,
    bool Exists,
    bool Encrypted,
    bool Default,
    string ConfigPath,
    string HistoryPath,
    string? Error);

public sealed record MergedEntry(string Source, string Entry);

/// <summary>What <c>configs.merge</c> did with one config, or would do with <c>test</c></summary>
public sealed record MergedConfig(
    string Name,
    IReadOnlyList<MergedEntry> Added,
    IReadOnlyList<MergedEntry> Skipped,
    IReadOnlyList<string> Settings,
    bool Plaintext,
    bool Proxy,
    bool Deleted,
    string? DeleteError);

public sealed record Counts(int Targets, int Unread, int Problems);

public sealed record SourceEntries(string Source, IReadOnlyList<string> Entries);

public sealed record Skipped(string What, string Why);

public sealed record Wiped(int Seen, int Validators, int Inbox);

/// <summary>A target's icon, from <c>icon.get</c></summary>
public sealed record Icon(string Mime, string Data)
{
    public byte[] Bytes() => Convert.FromBase64String(Data);
}

public sealed record EngineError(string Code, string Message, IReadOnlyList<string>? Choices = null);

public static class ErrorCodes
{
    public const string BadRequest = "bad_request";
    public const string UnknownOp = "unknown_op";
    public const string Locked = "locked";
    public const string WrongPassphrase = "wrong_passphrase";
    public const string StaleKey = "stale_key";
    public const string EncryptionUnavailable = "encryption_unavailable";
    public const string NoConfig = "no_config";
    public const string ConfigError = "config_error";
    public const string HistoryBusy = "history_busy";
    public const string Busy = "busy";
    public const string Ambiguous = "ambiguous";
    public const string Unrecognized = "unrecognized";
    public const string BadEntry = "bad_entry";
    public const string NotFound = "not_found";
    public const string IoError = "io_error";
    public const string Unreachable = "unreachable";
    public const string ProxyUnreachable = "proxy_unreachable";
    public const string UserAgentUnconfirmed = "user_agent_unconfirmed";
    public const string ConfigLocked = "config_locked";
    public const string PlaintextUnconfirmed = "plaintext_unconfirmed";
    public const string NotifyFailed = "notify_failed";
    public const string Internal = "internal";
}

/// <summary><c>status.named_user_agent</c>: <c>user_agent: youpdated</c> on an encrypted, proxied setup</summary>
public static class NamedUserAgent
{
    public const string Unconfirmed = "unconfirmed";
    public const string Confirmed = "confirmed";
}

public static class SelfWatch
{
    public const string Watching = "watching";
    public const string Declined = "declined";
    public const string Absent = "absent";
}

public static class RunBy
{
    public const string App = "app";
    public const string Cli = "cli";
}
