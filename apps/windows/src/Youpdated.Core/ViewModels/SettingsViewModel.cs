using CommunityToolkit.Mvvm.ComponentModel;
using Youpdated.Core.Contract;
using Youpdated.Core.Engine;
using Youpdated.Core.Platform;

namespace Youpdated.Core.ViewModels;

/// <summary>Settings → Privacy: proxy options</summary>
public enum ProxyChoice
{
    None,
    Tor,
    TorBrowser,
    Custom,
}

/// <summary>Settings. Start at login and Remember on this computer are OS-level (here)</summary>
public sealed partial class SettingsViewModel : ObservableObject
{
    /// <summary>Suggested when the digest is on</summary>
    public static readonly TimeOnly SuggestedDigest = new(18, 0);

    private readonly EngineClient _engine;
    private readonly IStartupRegistration _startup;
    private readonly ConfigScope _scope;
    private readonly Func<string?> _key;
    private readonly AppPreferences _preferences;
    private bool _applying;

    internal SettingsViewModel(
        EngineClient engine, IStartupRegistration startup, ConfigScope scope,
        Func<string?> key, InstalledVersion appVersion, AppPreferences preferences)
    {
        _engine = engine;
        _startup = startup;
        _scope = scope;
        _key = key;
        _preferences = preferences;
        AppVersion = appVersion;
        _applying = true;
        StartAtLogin = startup.IsEnabled;
        StartAtLoginDisabledByUser = startup.IsDisabledByUser;
        Remember = scope.ReadKey() is not null;
        _applying = false;
        ApplyPreferences();
    }

    internal void ApplyPreferences()
    {
        var before = _applying;
        _applying = true;
        HideSelfWatchSuggestions = _preferences.HideSelfWatchSuggestions;
        LockOnScreenLock = _preferences.AutoLock.OnScreenLock;
        LockIdleMinutes = _preferences.AutoLock.IdleMinutes;
        _applying = before;
    }

    /// <summary>The engine settings changed</summary>
    public event Action<Settings>? Changed;

    public static IReadOnlyList<int> IntervalChoices => Settings.IntervalChoices;

    public InstalledVersion AppVersion { get; }

    public Settings Current { get; private set; } = Settings.Defaults;

    [ObservableProperty]
    public partial int CheckIntervalHours { get; set; } = 6;

    [ObservableProperty]
    public partial bool DigestEnabled { get; set; }

    [ObservableProperty]
    public partial TimeOnly DigestTime { get; set; } = SuggestedDigest;

    [ObservableProperty]
    public partial bool OsNotifications { get; set; } = true;

    /// <summary>View → Show icons: real icons fetched by the engine</summary>
    [ObservableProperty]
    public partial bool ShowIcons { get; set; }

    /// <summary>View → Show icons → Fetch contributors' profile pictures</summary>
    [ObservableProperty]
    public partial bool ContributorIcons { get; set; }

    /// <summary>View → Show Add to Youpdated buttons, kept by the engine as add_buttons</summary>
    [ObservableProperty]
    public partial bool AddButtons { get; set; }

    [ObservableProperty]
    public partial bool CanSetAddButtons { get; private set; }

    [ObservableProperty]
    public partial bool StartAtLogin { get; set; }

    /// <summary>Turned off in Task Manager → Startup apps</summary>
    [ObservableProperty]
    public partial bool StartAtLoginDisabledByUser { get; private set; }

    /// <summary>"Remember on this computer": the key in Credential Manager</summary>
    [ObservableProperty]
    public partial bool Remember { get; set; }

    /// <summary>Privacy → Lock automatically: the setup is encrypted and the engine has <c>lock</c></summary>
    [ObservableProperty]
    public partial bool OffersAutoLock { get; set; }

    /// <summary>Privacy → Lock when Windows locks</summary>
    [ObservableProperty]
    public partial bool LockOnScreenLock { get; set; }

    /// <summary>Privacy → Lock when unused for, one of <see cref="AutoLock.IdleChoices"/> unless set some other way</summary>
    [ObservableProperty]
    public partial int LockIdleMinutes { get; set; } = AutoLock.DefaultIdleMinutes;

    public AutoLock AutoLock => new(LockOnScreenLock, LockIdleMinutes);

    /// <summary>The engine gives a key to store; one without <c>key.get</c> can't be stored</summary>
    [ObservableProperty]
    public partial bool CanRemember { get; set; }

    /// <summary>The engine can turn encryption on and off, and change the passphrase: it has the ops, and the
    /// <c>cryptography</c> package needed</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(ShowsEncryption))]
    public partial bool CanEncrypt { get; set; }

    /// <summary>The engine has the ops but not <c>cryptography</c>. Only an engine from the command line
    /// (<c>YOUPDATED_ENGINE</c>) can be missing it: the bundled one has it</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(NeedsEncryptionExtra))]
    public partial bool LacksCryptography { get; set; }

    /// <summary>Only an encrypted setup has a passphrase</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(ShowsEncryption), nameof(NeedsEncryptionExtra))]
    public partial bool IsEncrypted { get; private set; }

    /// <summary>The Encryption card, to turn it on or off, or to show it's on</summary>
    public bool ShowsEncryption => CanEncrypt || IsEncrypted;

    /// <summary>An install note in place of the Encryption card</summary>
    public bool NeedsEncryptionExtra => LacksCryptography && !IsEncrypted;

    [ObservableProperty]
    public partial string? EngineVersion { get; private set; }

    /// <summary>If the config watches Youpdated</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(OffersWatchSelf))]
    public partial bool WatchingSelf { get; private set; } = true;

    /// <summary>Advanced: hide youpdated self-tracking prompts</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(OffersWatchSelf))]
    public partial bool HideSelfWatchSuggestions { get; set; }

    /// <summary>About's Watch button</summary>
    public bool OffersWatchSelf => !WatchingSelf && !HideSelfWatchSuggestions;

    [ObservableProperty]
    public partial string? Error { get; private set; }

    /// <summary>Tor and Tor Browser's SOCKS ports</summary>
    public const string TorProxy = "socks5://127.0.0.1:9050";
    public const string TorBrowserProxy = "socks5://127.0.0.1:9150";

    /// <summary>If the engine can edit config privacy</summary>
    [ObservableProperty]
    public partial bool CanEditPrivacy { get; private set; }

    /// <summary>The config's privacy options</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasPrivacy), nameof(FastMode), nameof(UserAgentText), nameof(GapText), nameof(ConcurrencyText), nameof(TimeoutText))]
    public partial Privacy? Privacy { get; private set; }

    public bool HasPrivacy => Privacy is not null;

    public bool FastMode => Privacy?.FastMode ?? false;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(ProxyIsCustom))]
    public partial ProxyChoice ProxyChoice { get; private set; }

    public bool ProxyIsCustom => ProxyChoice == ProxyChoice.Custom;

    [ObservableProperty]
    public partial string ProxyAddress { get; set; } = "";

    [ObservableProperty]
    public partial bool PrivacySaving { get; private set; }

    [ObservableProperty]
    public partial string? PrivacyError { get; private set; }

    /// <summary>null for "rotate"</summary>
    public string? UserAgentText => Privacy is { UserAgent: not "rotate" } privacy ? privacy.UserAgent : null;

    /// <summary>"0.5-3 s"</summary>
    public string GapText => Privacy is { } privacy ? Seconds(privacy.Jitter) : "";

    public string ConcurrencyText => Privacy?.Concurrency.ToString(System.Globalization.CultureInfo.CurrentCulture) ?? "";

    public string TimeoutText => Privacy is { } privacy ? Seconds([privacy.Timeout]) : "";

    public static string Seconds(IReadOnlyList<double> values)
    {
        var shown = values.Count == 2 && values[0] == values[1] ? values.Take(1) : values;
        return string.Join("-", shown.Select(v => v.ToString("0.##", System.Globalization.CultureInfo.CurrentCulture))) + " s";
    }

    public static ProxyChoice ChoiceFor(string? proxy) => proxy switch
    {
        null => ProxyChoice.None,
        TorProxy => ProxyChoice.Tor,
        TorBrowserProxy => ProxyChoice.TorBrowser,
        _ => ProxyChoice.Custom,
    };

    public void SetEngine(HelloReply hello)
    {
        EngineVersion = hello.Commit is { } commit ? $"{hello.Engine} ({commit})" : hello.Engine;
        CanEditPrivacy = hello.Ops.Contains("privacy.set");
        CanEditNotify = hello.Ops.Contains("notify.set");
    }

    /// <summary>If the engine can edit the config's webhooks and command</summary>
    [ObservableProperty]
    public partial bool CanEditNotify { get; private set; }

    /// <summary>The config's webhooks and command</summary>
    [ObservableProperty]
    public partial Notify? Notify { get; private set; }

    /// <summary>Removing a webhook or the command failed</summary>
    [ObservableProperty]
    public partial string? NotifyError { get; private set; }

    public async Task LoadNotifyAsync(CancellationToken cancellationToken = default)
    {
        if (!CanEditNotify)
        {
            return;
        }
        try
        {
            Notify = (await _engine.NotifyGetAsync(cancellationToken)).Notify;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Notify = null;
        }
    }

    /// <summary>Replaces every webhook</summary>
    public Task<string?> SaveWebhooksAsync(IReadOnlyList<Webhook> webhooks) =>
        EditNotifyAsync(() => _engine.NotifySetWebhooksAsync(webhooks));

    /// <summary>Null removes the command</summary>
    public Task<string?> SaveCommandAsync(NotifyCommand? command) =>
        EditNotifyAsync(() => _engine.NotifySetCommandAsync(command));

    /// <summary>Saves a webhook added (<paramref name="index"/> null) or edited</summary>
    public Task<string?> SaveWebhookAsync(int? index, Webhook webhook)
    {
        var list = (Notify?.Webhooks ?? []).ToList();
        if (index is { } at && at >= 0 && at < list.Count)
        {
            list[at] = webhook;
        }
        else
        {
            list.Add(webhook);
        }
        return SaveWebhooksAsync(list);
    }

    public async Task RemoveWebhookAsync(int index)
    {
        var list = (Notify?.Webhooks ?? []).ToList();
        if (index < 0 || index >= list.Count)
        {
            return;
        }
        list.RemoveAt(index);
        NotifyError = await SaveWebhooksAsync(list);
    }

    public async Task RemoveCommandAsync() => NotifyError = await SaveCommandAsync(null);

    private async Task<string?> EditNotifyAsync(Func<Task<NotifyReply>> edit)
    {
        try
        {
            Notify = (await edit()).Notify;
            NotifyError = null;
            return null;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return exc.Message;
        }
    }

    /// <summary>Sends an example update</summary>
    public Task<string?> TestWebhookAsync(Webhook webhook) => TestNotifyAsync(() => _engine.NotifyTestAsync(webhook));

    public Task<string?> TestCommandAsync(NotifyCommand command) => TestNotifyAsync(() => _engine.NotifyTestAsync(command));

    private static async Task<string?> TestNotifyAsync(Func<Task<EmptyReply>> send)
    {
        try
        {
            await send();
            return null;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            return exc.Message;
        }
    }

    /// <summary>Locking: the proxy, webhooks, and commands are from the config</summary>
    public void Forget()
    {
        Privacy = null;
        ProxyAddress = "";
        PrivacyError = null;
        Notify = null;
        NotifyError = null;
    }

    /// <summary>Reads config privacy options</summary>
    public async Task LoadPrivacyAsync(CancellationToken cancellationToken = default)
    {
        if (!CanEditPrivacy)
        {
            return;
        }
        try
        {
            ApplyPrivacy((await _engine.PrivacyGetAsync(cancellationToken)).Privacy);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Privacy = null;
        }
    }

    /// <summary>None and the Tor ports save immediately; Custom waits for the address</summary>
    public Task ChooseProxyAsync(ProxyChoice choice)
    {
        PrivacyError = null;
        ProxyChoice = choice;
        switch (choice)
        {
            case ProxyChoice.None:
                return SavePrivacyAsync(new PrivacyPatch().Proxy(null));
            case ProxyChoice.Tor:
                return SavePrivacyAsync(new PrivacyPatch().Proxy(TorProxy));
            case ProxyChoice.TorBrowser:
                return SavePrivacyAsync(new PrivacyPatch().Proxy(TorBrowserProxy));
            default:
                if (ChoiceFor(ProxyAddress) != ProxyChoice.Custom)
                {
                    ProxyAddress = "";
                }
                return Task.CompletedTask;
        }
    }

    public bool CanUseAddress => !PrivacySaving && ProxyAddress.Trim() is { Length: > 0 } typed && typed != Privacy?.Proxy;

    public Task UseProxyAddressAsync() =>
        CanUseAddress ? SavePrivacyAsync(new PrivacyPatch().Proxy(ProxyAddress.Trim())) : Task.CompletedTask;

    public Task SetFastModeAsync(bool on) =>
        on == FastMode ? Task.CompletedTask : SavePrivacyAsync(new PrivacyPatch().FastMode(on));

    /// <summary>Asks before Youpdated names itself in requests on an encrypted, proxied setup; the page shows a dialog</summary>
    public Func<Task<bool>>? AskToConfirmUserAgent { get; set; }

    /// <summary>Agreed to in Settings → Privacy, kept in the history</summary>
    public event Action? UserAgentConfirmed;

    private async Task SavePrivacyAsync(PrivacyPatch patch)
    {
        PrivacyError = null;
        PrivacySaving = true;
        try
        {
            try
            {
                ApplyPrivacy((await _engine.PrivacySetAsync(patch)).Privacy);
            }
            catch (EngineException exc) when (exc.Is(ErrorCodes.UserAgentUnconfirmed))
            {
                if (AskToConfirmUserAgent is not { } ask || !await ask())
                {
                    RevertPrivacy();
                    return;
                }
                ApplyPrivacy((await _engine.PrivacySetAsync(patch.ConfirmUserAgent())).Privacy);
                UserAgentConfirmed?.Invoke();
            }
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            PrivacyError = exc.Message;
            // a custom address that failed stays
            if (ProxyChoice != ProxyChoice.Custom)
            {
                RevertPrivacy();
            }
            else
            {
                OnPropertyChanged(nameof(FastMode));
            }
        }
        finally
        {
            PrivacySaving = false;
            OnPropertyChanged(nameof(CanUseAddress));
        }
    }

    /// <summary>Back to what the config has</summary>
    private void RevertPrivacy()
    {
        if (Privacy is { } privacy)
        {
            ApplyPrivacy(privacy);
        }
        OnPropertyChanged(nameof(FastMode));
    }

    private void ApplyPrivacy(Privacy privacy)
    {
        Privacy = privacy;
        ProxyChoice = ChoiceFor(privacy.Proxy);
        if (ProxyChoice == ProxyChoice.Custom)
        {
            ProxyAddress = privacy.Proxy!;
        }
        OnPropertyChanged(nameof(CanUseAddress));
    }

    partial void OnProxyAddressChanged(string value) => OnPropertyChanged(nameof(CanUseAddress));

    public void SetStatus(StatusReply status)
    {
        IsEncrypted = status.Encrypted.Any;
        if (status.SelfWatch is { } selfWatch)
        {
            WatchingSelf = selfWatch == SelfWatch.Watching;
        }
    }

    public async Task LoadAsync(CancellationToken cancellationToken = default)
    {
        var reply = await _engine.SettingsGetAsync(cancellationToken);
        Apply(reply.Settings);
    }

    public void Apply(Settings settings)
    {
        _applying = true;
        try
        {
            Current = settings;
            CheckIntervalHours = settings.CheckIntervalHours;
            DigestEnabled = settings.Digest is not null;
            DigestTime = settings.Digest ?? SuggestedDigest;
            OsNotifications = settings.OsNotifications;
            ShowIcons = settings.ShowIcons;
            ContributorIcons = settings.ContributorIcons;
            AddButtons = settings.AddButtons == true;
            CanSetAddButtons = settings.AddButtons is not null;
        }
        finally
        {
            _applying = false;
        }
        Changed?.Invoke(settings);
    }

    /// <summary>"Watch Youpdated" in About: readd the self-watch entry</summary>
    public async Task WatchSelfAsync()
    {
        try
        {
            await _engine.ConfigInitAsync(selfWatch: true);
            WatchingSelf = true;
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
        }
    }

    partial void OnCheckIntervalHoursChanged(int value) =>
        Save(new SettingsPatch().CheckIntervalHours(value));

    partial void OnDigestEnabledChanged(bool value) =>
        Save(new SettingsPatch().Digest(value ? DigestTime : null));

    partial void OnDigestTimeChanged(TimeOnly value)
    {
        if (DigestEnabled)
        {
            Save(new SettingsPatch().Digest(value));
        }
    }

    partial void OnOsNotificationsChanged(bool value) =>
        Save(new SettingsPatch().OsNotifications(value));

    /// <summary>With multiple configs, contributors' pictures are one setting for all of them</summary>
    internal Func<bool> HasContributorIconsSwitch { get; set; } = () => false;

    /// <summary>The engine changes contributors' pictures along with it, unless they're sent too</summary>
    partial void OnShowIconsChanged(bool value) =>
        Save(HasContributorIconsSwitch()
            ? new SettingsPatch().ShowIcons(value).ContributorIcons(ContributorIcons)
            : new SettingsPatch().ShowIcons(value));

    internal Task SetContributorIconsAsync(bool on) => SaveAsync(new SettingsPatch().ContributorIcons(on));

    partial void OnContributorIconsChanged(bool value) =>
        Save(new SettingsPatch().ContributorIcons(value));

    partial void OnAddButtonsChanged(bool value) =>
        Save(new SettingsPatch().AddButtons(value));

    partial void OnLockOnScreenLockChanged(bool value) => SaveAutoLock();

    partial void OnLockIdleMinutesChanged(int value) => SaveAutoLock();

    private void SaveAutoLock()
    {
        if (!_applying)
        {
            _preferences.AutoLock = AutoLock;
        }
    }

    partial void OnHideSelfWatchSuggestionsChanged(bool value)
    {
        if (!_applying)
        {
            _preferences.HideSelfWatchSuggestions = value;
        }
    }

    partial void OnStartAtLoginChanged(bool value)
    {
        if (_applying)
        {
            return;
        }
        if (value)
        {
            _startup.Enable();
        }
        else
        {
            _startup.Disable();
        }
        StartAtLoginDisabledByUser = _startup.IsDisabledByUser;
    }

    partial void OnRememberChanged(bool value)
    {
        if (_applying)
        {
            return;
        }
        if (!value)
        {
            _scope.DeleteKey();
        }
        else if (_key() is { } key)
        {
            _scope.WriteKey(key);
        }
        else
        {
            // Nothing unlocked yet to remember
            _applying = true;
            Remember = false;
            _applying = false;
        }
    }

    /// <summary>The last change being saved</summary>
    internal Task PendingSave { get; private set; } = Task.CompletedTask;

    /// <summary>The passphrase was entered with "Remember", so its key is stored</summary>
    public void Remembered()
    {
        _applying = true;
        Remember = true;
        _applying = false;
    }

    internal void ReadRemembered()
    {
        _applying = true;
        Remember = _scope.ReadKey() is not null;
        _applying = false;
    }

    /// <summary>The stored key went stale, or "Remember" was unchecked</summary>
    public void Forgotten()
    {
        _applying = true;
        Remember = false;
        _applying = false;
    }

    private void Save(SettingsPatch patch)
    {
        if (!_applying)
        {
            PendingSave = SaveAsync(patch);
        }
    }

    private async Task SaveAsync(SettingsPatch patch)
    {
        try
        {
            var reply = await _engine.SettingsSetAsync(patch);
            Error = null;
            Apply(reply.Settings);
        }
        catch (Exception exc) when (exc is EngineException or EngineUnavailableException or EngineExitedException or EngineProtocolException)
        {
            Error = exc.Message;
            Apply(Current);
        }
    }
}
