using System.Text.Json;
using System.Text.Json.Nodes;
using Youpdated.Core.Contract;
using Youpdated.Core.ViewModels;

namespace Youpdated.Core.Engine;

public sealed record ClientInfo(string Name, string Version, string Platform);

/// <summary>Sort orders <c>inbox.list</c> accepts</summary>
public enum InboxSort
{
    Newest,
    Priority,
    Source,
    Name,
}

/// <summary>Filters for <c>inbox.list</c></summary>
public sealed record InboxQuery(
    bool UnreadOnly = false,
    string? Source = null,
    TargetKey? Target = null,
    InboxSort Sort = InboxSort.Newest,
    int Limit = 100,
    string? Cursor = null);

public sealed record MergeSource(ConfigName Name, string? Passphrase = null, string? Key = null)
{
    internal JsonObject ToJson()
    {
        var source = new JsonObject { ["name"] = Name.Value };
        if (Passphrase is not null)
        {
            source["passphrase"] = Passphrase;
        }
        if (Key is not null)
        {
            source["key"] = Key;
        }
        return source;
    }

    public override string ToString() => Name.Value;
}

public abstract record ImportSource
{
    public static IReadOnlyList<string> Formats { get; } = ["package.json", "requirements.txt", "pyproject.toml", "Brewfile"];

    public sealed record File(string Path) : ImportSource;

    public sealed record Content(string Text, string Format) : ImportSource;

    internal JsonObject ToJson() => this switch
    {
        File file => new JsonObject { ["path"] = file.Path },
        Content content => new JsonObject { ["content"] = content.Text, ["format"] = content.Format },
        _ => throw new InvalidOperationException(),
    };
}

/// <summary>All ops of contract v1</summary>
public sealed class EngineClient(IEngineChannel channel)
{
    public IEngineChannel Channel => channel;

    public event Action<ProgressEvent>? Progress
    {
        add => channel.Progress += value;
        remove => channel.Progress -= value;
    }

    public event Action<TargetKey>? IconArrived
    {
        add => channel.IconArrived += value;
        remove => channel.IconArrived -= value;
    }

    public Task<HelloReply> HelloAsync(ClientInfo client, CancellationToken cancellationToken = default) =>
        channel.SendAsync("hello", new JsonObject
        {
            ["client"] = new JsonObject
            {
                ["name"] = client.Name,
                ["version"] = client.Version,
                ["platform"] = client.Platform,
            },
        }, ContractJson.Default.HelloReply, cancellationToken);

    public Task<UnlockReply> UnlockAsync(string passphrase, CancellationToken cancellationToken = default) =>
        channel.SendAsync("unlock", new JsonObject { ["passphrase"] = passphrase },
            ContractJson.Default.UnlockReply, cancellationToken);

    /// <summary>With a key from <see cref="KeyGetAsync"/></summary>
    public Task<UnlockReply> UnlockWithKeyAsync(string key, CancellationToken cancellationToken = default) =>
        channel.SendAsync("unlock", new JsonObject { ["key"] = key },
            ContractJson.Default.UnlockReply, cancellationToken);

    /// <summary>The setup's key</summary>
    public Task<KeyReply> KeyGetAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("key.get", null, ContractJson.Default.KeyReply, cancellationToken);

    /// <summary>Encrypts a plain setup under a new key the passphrase wraps; the engine stays unlocked</summary>
    public Task<EncryptionReply> EncryptionEnableAsync(string passphrase, CancellationToken cancellationToken = default) =>
        channel.SendAsync("encryption.enable", new JsonObject { ["passphrase"] = passphrase },
            ContractJson.Default.EncryptionReply, cancellationToken);

    /// <summary>A new passphrase and key: a key from <see cref="KeyGetAsync"/> before this no longer unlocks</summary>
    public Task<EncryptionReply> EncryptionChangeAsync(
        string passphrase, string newPassphrase, CancellationToken cancellationToken = default) =>
        channel.SendAsync("encryption.change",
            new JsonObject { ["passphrase"] = passphrase, ["new_passphrase"] = newPassphrase },
            ContractJson.Default.EncryptionReply, cancellationToken);

    /// <summary>Writes the setup back in plain text</summary>
    public Task<EncryptionReply> EncryptionDisableAsync(string passphrase, CancellationToken cancellationToken = default) =>
        channel.SendAsync("encryption.disable", new JsonObject { ["passphrase"] = passphrase },
            ContractJson.Default.EncryptionReply, cancellationToken);

    /// <summary>Forgets the key and passphrase until <c>unlock</c></summary>
    public Task<LockReply> LockAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("lock", null, ContractJson.Default.LockReply, cancellationToken);

    public Task<StatusReply> StatusAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("status", null, ContractJson.Default.StatusReply, cancellationToken);

    /// <summary>Check everything, only <paramref name="targets"/> or <paramref name="sources"/></summary>
    public Task<CheckReply> CheckAsync(
        IReadOnlyList<TargetKey>? targets = null, bool notify = true, CancellationToken cancellationToken = default,
        IReadOnlyList<string>? sources = null)
    {
        var parameters = new JsonObject();
        if (targets is { Count: > 0 })
        {
            parameters["targets"] = JsonSerializer.SerializeToNode(targets.ToList(), ContractJson.Default.ListTargetKey);
        }
        if (sources is { Count: > 0 })
        {
            parameters["sources"] = new JsonArray([.. sources.Select(source => (JsonNode?)source)]);
        }
        if (!notify)
        {
            parameters["notify"] = false;
        }
        return channel.SendAsync("check", parameters, ContractJson.Default.CheckReply, cancellationToken);
    }

    public Task<InboxListReply> InboxListAsync(InboxQuery query, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject { ["limit"] = query.Limit };
        if (query.UnreadOnly)
        {
            parameters["unread"] = true;
        }
        if (query.Source is not null)
        {
            parameters["source"] = query.Source;
        }
        if (query.Target is not null)
        {
            parameters["target"] = JsonSerializer.SerializeToNode(query.Target, ContractJson.Default.TargetKey);
        }
        if (query.Sort != InboxSort.Newest)
        {
            parameters["sort"] = query.Sort.ToString().ToLowerInvariant();
        }
        if (query.Cursor is not null)
        {
            parameters["cursor"] = query.Cursor;
        }
        return channel.SendAsync("inbox.list", parameters, ContractJson.Default.InboxListReply, cancellationToken);
    }

    /// <summary>Every page of <paramref name="query"/>, up to <paramref name="max"/> items</summary>
    public async Task<(List<InboxItem> Items, int Unread)> InboxListAllAsync(
        InboxQuery query, int max = 2000, CancellationToken cancellationToken = default)
    {
        var items = new List<InboxItem>();
        var page = query with { Limit = 500, Cursor = null };
        while (true)
        {
            var reply = await InboxListAsync(page, cancellationToken).ConfigureAwait(false);
            items.AddRange(reply.Items);
            if (reply.Cursor is null || items.Count >= max)
            {
                return (items, reply.Unread);
            }
            page = page with { Cursor = reply.Cursor };
        }
    }

    public Task<InboxMarkReply> InboxMarkAsync(
        IReadOnlyList<string> ids, bool read, CancellationToken cancellationToken = default) =>
        channel.SendAsync("inbox.mark", new JsonObject
        {
            ["read"] = read,
            ["ids"] = new JsonArray([.. ids.Select(id => (JsonNode?)id)]),
        }, ContractJson.Default.InboxMarkReply, cancellationToken);

    public Task<InboxMarkReply> InboxMarkAllAsync(
        bool read, string? source = null, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject { ["read"] = read, ["all"] = true };
        if (source is not null)
        {
            parameters["source"] = source;
        }
        return channel.SendAsync("inbox.mark", parameters, ContractJson.Default.InboxMarkReply, cancellationToken);
    }

    public Task<UpcomingListReply> UpcomingListAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("upcoming.list", new JsonObject(), ContractJson.Default.UpcomingListReply, cancellationToken);

    public Task<InboxDeleteReply> InboxDeleteAsync(IReadOnlyList<string> ids, CancellationToken cancellationToken = default) =>
        channel.SendAsync("inbox.delete", new JsonObject
        {
            ["ids"] = new JsonArray([.. ids.Select(id => (JsonNode?)id)]),
        }, ContractJson.Default.InboxDeleteReply, cancellationToken);

    public Task<InboxSnoozeReply> InboxSnoozeAsync(
        IReadOnlyList<string> ids, int minutes = 60, CancellationToken cancellationToken = default) =>
        channel.SendAsync("inbox.snooze", new JsonObject
        {
            ["ids"] = new JsonArray([.. ids.Select(id => (JsonNode?)id)]),
            ["minutes"] = minutes,
        }, ContractJson.Default.InboxSnoozeReply, cancellationToken);

    public Task<TargetsListReply> TargetsListAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("targets.list", null, ContractJson.Default.TargetsListReply, cancellationToken);

    /// <summary>Without <paramref name="retry"/>, a connection that fails isn't tried again.
    /// Like a digest's <c>wait</c>, only when <c>hello.ops</c> has <c>pending.add</c></summary>
    public Task<PreviewReply> TargetsPreviewAsync(
        string value, string? source = null, bool retry = true, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject { ["value"] = value };
        if (!retry)
        {
            parameters["retry"] = false;
        }
        if (source is not null)
        {
            parameters["source"] = source;
        }
        return channel.SendAsync("targets.preview", parameters, ContractJson.Default.PreviewReply, cancellationToken);
    }

    /// <summary><paramref name="installed"/> is the version you have of the one entry</summary>
    public Task<TargetsAddReply> TargetsAddAsync(
        string source, IReadOnlyList<string> entries, string? installed = null, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject
        {
            ["source"] = source,
            ["entries"] = new JsonArray([.. entries.Select(entry => (JsonNode?)entry)]),
        };
        if (installed is not null)
        {
            parameters["installed"] = installed;
        }
        return channel.SendAsync("targets.add", parameters, ContractJson.Default.TargetsAddReply, cancellationToken);
    }

    public Task<TargetsRemoveReply> TargetsRemoveAsync(
        TargetKey target, bool wipe, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject { ["source"] = target.Source, ["key"] = target.Key };
        if (wipe)
        {
            parameters["wipe"] = true;
        }
        return channel.SendAsync("targets.remove", parameters, ContractJson.Default.TargetsRemoveReply, cancellationToken);
    }

    /// <summary>The additions made without a connection. Only when <c>hello.ops</c> has <c>pending.add</c></summary>
    public Task<PendingReply> PendingListAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("pending.list", null, ContractJson.Default.PendingReply, cancellationToken);

    public Task<PendingReply> PendingAddAsync(
        string value, string? source, Priority priority, string? installed = null, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject
        {
            ["value"] = value,
            ["priority"] = JsonSerializer.SerializeToNode(priority, ContractJson.Default.Priority),
        };
        if (source is not null)
        {
            parameters["source"] = source;
        }
        if (installed is not null)
        {
            parameters["installed"] = installed;
        }
        return channel.SendAsync("pending.add", parameters, ContractJson.Default.PendingReply, cancellationToken);
    }

    /// <summary>Null for all</summary>
    public Task<PendingReply> PendingRemoveAsync(IReadOnlyList<string>? ids = null, CancellationToken cancellationToken = default) =>
        channel.SendAsync("pending.remove",
            ids is null ? null : new JsonObject { ["ids"] = new JsonArray([.. ids.Select(id => (JsonNode?)id)]) },
            ContractJson.Default.PendingReply, cancellationToken);

    /// <summary>Looks one up and adds it</summary>
    public Task<PendingResolveReply> PendingResolveAsync(string id, CancellationToken cancellationToken = default) =>
        channel.SendAsync("pending.resolve", new JsonObject { ["item"] = id },
            ContractJson.Default.PendingResolveReply, cancellationToken);

    public Task<ImportPreviewReply> ImportPreviewAsync(ImportSource source, CancellationToken cancellationToken = default) =>
        channel.SendAsync("import.preview", source.ToJson(), ContractJson.Default.ImportPreviewReply, cancellationToken);

    public Task<ImportApplyReply> ImportApplyAsync(ImportSource source, CancellationToken cancellationToken = default) =>
        channel.SendAsync("import.apply", source.ToJson(), ContractJson.Default.ImportApplyReply, cancellationToken);

    public Task<SettingsReply> SettingsGetAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("settings.get", null, ContractJson.Default.SettingsReply, cancellationToken);

    public Task<SettingsReply> SettingsSetAsync(SettingsPatch patch, CancellationToken cancellationToken = default) =>
        channel.SendAsync("settings.set", new JsonObject { ["settings"] = patch.ToJson() },
            ContractJson.Default.SettingsReply, cancellationToken);

    /// <summary>Only when <c>hello.ops</c> has <c>privacy.get</c></summary>
    public Task<PrivacyReply> PrivacyGetAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("privacy.get", null, ContractJson.Default.PrivacyReply, cancellationToken);

    /// <summary>An unreachable proxy is <c>proxy_unreachable</c>, and not saved. A change that leaves
    /// <c>user_agent: youpdated</c> unconfirmed is <c>user_agent_unconfirmed</c> without <see cref="PrivacyPatch.ConfirmUserAgent"/></summary>
    public Task<PrivacyReply> PrivacySetAsync(PrivacyPatch patch, CancellationToken cancellationToken = default) =>
        channel.SendAsync("privacy.set", patch.ToJson(), ContractJson.Default.PrivacyReply, cancellationToken);

    /// <summary>Only when <c>hello.ops</c> has <c>notify.get</c></summary>
    public Task<NotifyReply> NotifyGetAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("notify.get", null, ContractJson.Default.NotifyReply, cancellationToken);

    /// <summary>Replaces every webhook</summary>
    public Task<NotifyReply> NotifySetWebhooksAsync(IReadOnlyList<Webhook> webhooks, CancellationToken cancellationToken = default) =>
        channel.SendAsync("notify.set", new JsonObject
        {
            ["webhooks"] = new JsonArray([.. webhooks.Select(hook => (JsonNode?)NotifyJson.ToJson(hook))]),
        }, ContractJson.Default.NotifyReply, cancellationToken);

    /// <summary>Replaces the command, or removes it when null</summary>
    public Task<NotifyReply> NotifySetCommandAsync(NotifyCommand? command, CancellationToken cancellationToken = default) =>
        channel.SendAsync("notify.set", new JsonObject
        {
            ["command"] = command is null ? null : NotifyJson.ToJson(command),
        }, ContractJson.Default.NotifyReply, cancellationToken);

    /// <summary>Sends an example update with its rules. Failure is <c>notify_failed</c></summary>
    public Task<EmptyReply> NotifyTestAsync(Webhook webhook, CancellationToken cancellationToken = default) =>
        channel.SendAsync("notify.test", new JsonObject { ["webhook"] = NotifyJson.ToJson(webhook) },
            ContractJson.Default.EmptyReply, cancellationToken);

    public Task<EmptyReply> NotifyTestAsync(NotifyCommand command, CancellationToken cancellationToken = default) =>
        channel.SendAsync("notify.test", new JsonObject { ["command"] = NotifyJson.ToJson(command) },
            ContractJson.Default.EmptyReply, cancellationToken);

    public Task<PriorityReply> PrioritySetAsync(
        TargetKey target, Priority priority, CancellationToken cancellationToken = default) =>
        channel.SendAsync("priority.set", new JsonObject
        {
            ["source"] = target.Source,
            ["key"] = target.Key,
            ["priority"] = JsonSerializer.SerializeToNode(priority, ContractJson.Default.Priority),
        }, ContractJson.Default.PriorityReply, cancellationToken);

    /// <summary>The entry's <c>installed:</c> version, or none for null. Only when <c>hello.ops</c> has <c>installed.set</c></summary>
    public Task<InstalledReply> InstalledSetAsync(
        TargetKey target, string? version, CancellationToken cancellationToken = default) =>
        channel.SendAsync("installed.set", new JsonObject
        {
            ["source"] = target.Source,
            ["key"] = target.Key,
            ["version"] = version,
        }, ContractJson.Default.InstalledReply, cancellationToken);

    /// <summary>Only when <c>hello.ops</c> has <c>filters.get</c></summary>
    public Task<Filters> FiltersGetAsync(TargetKey target, CancellationToken cancellationToken = default) =>
        channel.SendAsync("filters.get", new JsonObject { ["source"] = target.Source, ["key"] = target.Key },
            ContractJson.Default.Filters, cancellationToken);

    public Task<Filters> FiltersSetAsync(
        TargetKey target, IReadOnlyList<string> match, bool skipPrereleases, Bump bump, string? min,
        IReadOnlyList<string>? skipTags = null, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject
        {
            ["source"] = target.Source,
            ["key"] = target.Key,
            ["match"] = new JsonArray([.. match.Select(glob => (JsonNode?)glob)]),
            ["skip_prereleases"] = skipPrereleases,
            ["bump"] = JsonSerializer.SerializeToNode(bump, ContractJson.Default.Bump),
        };
        if (min is not null)
        {
            parameters["min"] = min;
        }
        if (skipTags is not null)
        {
            parameters["skip_tags"] = new JsonArray([.. skipTags.Select(tag => (JsonNode?)tag)]);
        }
        return channel.SendAsync("filters.set", parameters, ContractJson.Default.Filters, cancellationToken);
    }

    /// <summary>What these rules would keep; <paramref name="refresh"/> has the engine re-ask</summary>
    public Task<FiltersPreview> FiltersPreviewAsync(
        TargetKey target, IReadOnlyList<string>? match = null, bool skipPrereleases = false, Bump bump = Bump.Any,
        string? min = null, bool refresh = false, CancellationToken cancellationToken = default)
    {
        var parameters = new JsonObject { ["source"] = target.Source, ["key"] = target.Key };
        if (match is { Count: > 0 })
        {
            parameters["match"] = new JsonArray([.. match.Select(glob => (JsonNode?)glob)]);
        }
        if (skipPrereleases)
        {
            parameters["skip_prereleases"] = true;
        }
        if (bump != Bump.Any)
        {
            parameters["bump"] = JsonSerializer.SerializeToNode(bump, ContractJson.Default.Bump);
        }
        if (min is not null)
        {
            parameters["min"] = min;
        }
        if (refresh)
        {
            parameters["refresh"] = true;
        }
        return channel.SendAsync("filters.preview", parameters, ContractJson.Default.FiltersPreview, cancellationToken);
    }

    public Task<ProblemsListReply> ProblemsListAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("problems.list", null, ContractJson.Default.ProblemsListReply, cancellationToken);

    /// <summary>With <paramref name="wait"/>, it stays held when no webhook it goes to can be connected to</summary>
    public Task<DigestReply> DigestSendAsync(bool wait = false, CancellationToken cancellationToken = default) =>
        channel.SendAsync("digest.send", wait ? new JsonObject { ["wait"] = true } : null, ContractJson.Default.DigestReply, cancellationToken);

    public Task<SnapshotReply> SnapshotWriteAsync(string path, CancellationToken cancellationToken = default) =>
        channel.SendAsync("snapshot.write", new JsonObject { ["path"] = path },
            ContractJson.Default.SnapshotReply, cancellationToken);

    public Task<ConfigInitReply> ConfigInitAsync(bool selfWatch = true, CancellationToken cancellationToken = default) =>
        channel.SendAsync("config.init", selfWatch ? null : new JsonObject { ["self_watch"] = false },
            ContractJson.Default.ConfigInitReply, cancellationToken);

    public Task<ConfigsReply> ConfigsListAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("configs.list", null, ContractJson.Default.ConfigsReply, cancellationToken);

    public Task<DefaultConfigReply> ConfigsSetDefaultAsync(ConfigName name, CancellationToken cancellationToken = default) =>
        channel.SendAsync("configs.set_default", new JsonObject { ["name"] = name.Value },
            ContractJson.Default.DefaultConfigReply, cancellationToken);

    public Task<RenameConfigReply> ConfigsRenameAsync(ConfigName from, ConfigName to, CancellationToken cancellationToken = default) =>
        channel.SendAsync("configs.rename", new JsonObject { ["from"] = from.Value, ["to"] = to.Value },
            ContractJson.Default.RenameConfigReply, cancellationToken);

    public Task<RemoveConfigReply> ConfigsRemoveAsync(ConfigName name, CancellationToken cancellationToken = default) =>
        channel.SendAsync("configs.remove", new JsonObject { ["name"] = name.Value },
            ContractJson.Default.RemoveConfigReply, cancellationToken);

    public Task<MergeReply> ConfigsMergeAsync(
        IReadOnlyList<MergeSource> from, bool delete = false, bool test = false, bool allowPlaintext = false,
        CancellationToken cancellationToken = default) =>
        channel.SendAsync("configs.merge", new JsonObject
        {
            ["from"] = new JsonArray([.. from.Select(source => (JsonNode?)source.ToJson())]),
            ["delete"] = delete,
            ["test"] = test,
            ["allow_plaintext"] = allowPlaintext,
        }, ContractJson.Default.MergeReply, cancellationToken);

    public Task<IconReply> IconGetAsync(TargetKey target, CancellationToken cancellationToken = default) =>
        channel.SendAsync("icon.get", new JsonObject { ["source"] = target.Source, ["key"] = target.Key },
            ContractJson.Default.IconReply, cancellationToken);

    /// <summary>A contributor's GitHub picture</summary>
    public Task<IconReply> AvatarGetAsync(string github, CancellationToken cancellationToken = default) =>
        channel.SendAsync("avatar.get", new JsonObject { ["github"] = github }, ContractJson.Default.IconReply, cancellationToken);

    /// <summary>Only when <c>hello.ops</c> has <c>app.release</c></summary>
    public Task<AppReleaseReply> AppReleaseAsync(string tag, CancellationToken cancellationToken = default) =>
        channel.SendAsync("app.release", new JsonObject { ["tag"] = tag }, ContractJson.Default.AppReleaseReply, cancellationToken);

    public Task<EmptyReply> ShutdownAsync(CancellationToken cancellationToken = default) =>
        channel.SendAsync("shutdown", null, ContractJson.Default.EmptyReply, cancellationToken);
}
